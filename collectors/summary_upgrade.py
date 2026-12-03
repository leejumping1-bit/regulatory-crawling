"""
규칙기반 fallback 요약을 AI 요약으로 자동 업그레이드한다.

왜 필요한가:
  scheduled_crawl.yml 은 매일 2026-01 부터 다시 훑어 같은 문서를 upsert하지만,
  요약은 "이번에 새로 받은 본문"으로만 다시 만들어진다. GEMINI_API_KEY 없이 돈
  실행에서 규칙기반 발췌 요약으로 저장된 항목은, 이후 키가 등록된 실행에서도
  본문이 그대로면 요약이 그대로 남는다(수집기가 기존 요약을 재사용).

규칙:
  - summary_pinned: true 로 사람이 고정한 항목은 건드리지 않는다.
  - 가장 최신 문서부터 처리한다(개정·업데이트일 → 발표일 내림차순,
    2026년 이전 발표·상시 문서는 맨 뒤).
  - 항목 하나를 처리할 때마다 바로 저장해, 중간에 멈춰도 그때까지의 결과가 남는다.
  - API 할당량(429 / quota exceeded 등)이 바닥나면 최신 항목까지 반영된 상태로
    안전하게 멈추고, 남은 항목은 다음 실행에서 이어서 처리한다.
"""
from datetime import datetime, timezone

from collectors import summarizer
from collectors.store import load_previous_snapshot, save_regulations

# 규칙기반 fallback 요약에만 있는 표식.
RULE_BASED_MARKERS = ("[요약 한계] 규칙기반", "아래 내용은 원문에서")
# AI 요약으로 인정할 최소 조건.
AI_SUMMARY_MARKERS = ("[문서 목적]", "[적용 범위]")
LEDGER_PUBLISH_START = "2026-01"
DATE_FIELDS = ("change_date", "revision_date", "publish_date")


def is_rule_based_summary(item):
    """True when the stored summary is a rule-based fallback rather than AI text."""
    if not isinstance(item, dict):
        return False
    text = item.get("summary")
    if not isinstance(text, str) or not text.strip():
        return False
    if item.get("summary_pinned") is True:
        return False
    return any(marker in text for marker in RULE_BASED_MARKERS)


def _valid_date(value):
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if len(value) < 7 or not value[:4].isdigit() or value[4] != "-" or not value[5:7].isdigit():
        return ""
    return value


def document_date(item):
    """Latest official date the item carries (ISO text sorts correctly)."""
    dates = [_valid_date(item.get(field)) for field in DATE_FIELDS]
    dates = [date for date in dates if date]
    return max(dates) if dates else ""


def is_standing_or_pre_2026(item):
    """상시 문서이거나 2026년 이전 발표 문서 — 업그레이드 우선순위에서 맨 뒤."""
    if item.get("search_month") == "상시":
        return True
    published = _valid_date(item.get("publish_date"))
    if not published:
        return True
    return published[:7] < LEDGER_PUBLISH_START


def upgrade_sort_key(item):
    """Sort key for newest-first processing, standing/pre-2026 documents last."""
    return (0 if is_standing_or_pre_2026(item) else 1, document_date(item))


def source_text_for(item):
    """Return the official text to summarize: stored snapshot, else source excerpt.

    Returns None when neither holds enough text to summarize from; such an item is
    skipped rather than overwritten with another rule-based excerpt.
    """
    snapshot = load_previous_snapshot(item.get("publisher") or "", item.get("doc_no") or "")
    if isinstance(snapshot, str) and len(snapshot.strip()) >= 200:
        return snapshot
    source = item.get("summary_source")
    if isinstance(source, dict):
        text = source.get("text")
        if isinstance(text, str) and len(text.strip()) >= 200:
            return text
    return None


def _is_ai_summary(text):
    if not isinstance(text, str):
        return False
    stripped = text.strip()
    if len(stripped) < 80:
        return False
    if any(marker in stripped for marker in RULE_BASED_MARKERS):
        return False
    if not summarizer.is_korean_text(stripped):
        return False
    return any(marker in stripped for marker in AI_SUMMARY_MARKERS)


def upgrade_rule_based_summaries(items=None, *, limit=None, save=None,
                                 summarize=None, logger=print):
    """Re-summarize rule-based fallback items with the configured LLM, newest first.

    ``items`` is modified in place and saved after each successful upgrade, so an
    interrupted or quota-limited run keeps everything it already produced.
    """
    summarize = summarize or summarizer.summarize
    save = save or save_regulations
    items = items if items is not None else []
    report = {
        "candidates": 0,
        "upgraded": 0,
        "skipped_no_source": 0,
        "failed": 0,
        "remaining": 0,
        "stopped": None,
        "order": [],
    }

    candidates = [item for item in items if is_rule_based_summary(item)]
    candidates.sort(key=upgrade_sort_key, reverse=True)
    report["candidates"] = len(candidates)
    report["remaining"] = len(candidates)
    if not candidates:
        return report

    if not summarizer.ai_configured():
        report["stopped"] = "no_api_key"
        return report

    processed = 0
    for item in candidates:
        if limit is not None and processed >= limit:
            report["stopped"] = "limit_reached"
            break
        if summarizer.ai_quota_exhausted():
            report["stopped"] = "quota_exhausted"
            break
        if not summarizer.ai_budget_available():
            report["stopped"] = "daily_limit"
            break

        source = source_text_for(item)
        if not source:
            report["skipped_no_source"] += 1
            continue

        previous = item.get("summary")
        upgraded = summarize(item.get("title") or "", source)
        processed += 1
        if not _is_ai_summary(upgraded) or upgraded == previous:
            report["failed"] += 1
            if summarizer.ai_quota_exhausted():
                report["stopped"] = "quota_exhausted"
                break
            continue

        item["summary"] = upgraded
        item["summary_upgraded_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        report["upgraded"] += 1
        report["order"].append(item.get("no"))
        logger(f"[summary-upgrade] No.{item.get('no')} {item.get('publisher')} -> AI 요약")
        # 항목마다 저장: 할당량 소진/중단 시에도 지금까지의 결과가 남는다.
        save(items)

    report["remaining"] = (report["candidates"] - report["upgraded"]
                           - report["skipped_no_source"])
    return report


def upgrade_summary_message(report):
    """One-line status text for the crawl log/UI."""
    if not report.get("candidates"):
        return "규칙기반 요약 없음"
    if report.get("stopped") == "no_api_key":
        return (f"규칙기반 요약 {report['candidates']}건 · API 키 없음"
                "(GEMINI_API_KEY 등록 시 다음 실행에서 AI 요약으로 자동 업그레이드)")
    parts = [f"AI 요약 업그레이드 {report.get('upgraded', 0)}/{report['candidates']}건"]
    if report.get("skipped_no_source"):
        parts.append(f"원문 없음 {report['skipped_no_source']}건")
    if report.get("failed"):
        parts.append(f"실패 {report['failed']}건")
    if report.get("remaining"):
        parts.append(f"남은 {report['remaining']}건은 다음 실행에서 처리")
    stopped = report.get("stopped")
    if stopped == "quota_exhausted":
        parts.append("API 할당량 소진으로 중단")
    elif stopped == "daily_limit":
        parts.append("일일 요청 한도 도달로 중단")
    elif stopped == "limit_reached":
        parts.append("이번 실행 처리 한도 도달")
    return " · ".join(parts)
