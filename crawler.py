"""
자동 수집 오케스트레이터.

두 가지 모드:
  1) 전체(since) 모드 — 2026-01부터 전체를 훑는다. 시간이 오래 걸릴 수 있으므로
     GitHub Actions(백그라운드, 타임아웃 여유 큼)의 매일 스케줄 실행이 이 모드를 담당한다.
     python crawler.py --since 2026-01

  2) 오늘자(today-only) 모드 — 오늘 날짜로 게시된 항목만 빠르게 확인한다.
     Streamlit 화면의 "지금 실행" 버튼이 이 모드를 사용한다(요청/응답 시간 제한이 있는
     플랫폼이라 오래 걸리는 전체 스캔은 부적합하기 때문).
     python crawler.py --today-only

각 기관 수집기(collectors/*.py)가 today_only 파라미터를 직접 지원하면 그걸 쓰고
(예: mdcg.py — 페이지네이션을 오늘 날짜에서 바로 멈춰 빠르다), 아직 지원하지 않는
수집기는 이번 달(since=이번달)로 조회 범위를 좁힌 뒤 결과를 오늘 날짜로 한 번 더
걸러내는 차선책을 쓴다(완벽히 빠르진 않지만 안전하게 동작한다).
"""
import argparse
import importlib
import inspect
import sys
import os
import time
import json
from pathlib import Path
from datetime import date, datetime, timezone

sys.path.append(os.path.dirname(__file__))
from collectors.store import upsert_regulations, load_regulations  # noqa: E402
from collectors.excerpt_summary import ExcerptSummarizer  # noqa: E402
from collectors.summary_upgrade import (  # noqa: E402
    upgrade_rule_based_summaries,
    upgrade_summary_message,
)

# MFDS(가장 느림 — 3개 게시판 × 상세페이지 × 첨부다운로드)를 마지막 순서로 배치.
# 앞선 기관들이 먼저 저장을 마치면, MFDS 단계에서 시간이 오래 걸리거나
# 플랫폼 타임아웃으로 중단되더라도 이미 저장된 데이터는 보존된다.
AUTO_AGENCIES = ["mdcg", "fda", "mhra", "mdsap", "tga", "health_canada", "pmda", "mfds"]
MDSAP_STATUS_PATH = Path(__file__).parent / "data" / "mdsap_status.json"


def _write_mdsap_status(status, sources=None):
    """Persist only public, non-sensitive monitoring metadata."""
    MDSAP_STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = MDSAP_STATUS_PATH.with_suffix(".tmp")
    payload = {"status": status, "checked_at": datetime.now(timezone.utc).isoformat()}
    if sources is not None:
        payload["sources"] = {name: sources.get(name) if sources.get(name) in {"ok", "error"} else "unknown"
                              for name in ("p0002", "documents_rss", "news_rss")}
    temporary.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(MDSAP_STATUS_PATH)


def _mdsap_public_reasons(error):
    """Emit only fixed public diagnostic messages, never arbitrary exception text."""
    allowed = (
        'priority version or exact official PDF link unavailable or ambiguous',
        'official URL prohibited or invalid', 'unexpected HTTP status',
        'response too large', 'reader source URL mismatch', 'cover title mismatch',
        'cover version mismatch', 'cover revision date missing',
        'revision history missing', 'current revision history not verified',
        'revision history empty or too large', 'extracted text too large',
        'document feed empty or invalid',
    )
    parts = error.split('; ') if isinstance(error, str) else []
    reasons = []
    for part in parts:
        if part.startswith('P0002 현재 확인 실패: '):
            detail = part[len('P0002 현재 확인 실패: '):]
            reasons.append('P0002: ' + (detail if detail in allowed else 'source retrieval or validation failed'))
        elif part.startswith('RSS 확인 실패 ('):
            reasons.append('RSS: source retrieval or validation failed')
        elif part.startswith('RSS 신규 개정 '):
            reasons.append('RSS: newer revision conflicts with detail page')
    return '; '.join(dict.fromkeys(reasons)) or '원인 미확인'


def _run_agency(mod, since_year, since_month, today_only):
    """today_only를 기관 수집기가 지원하면 그대로 넘기고, 아니면 이번 달로 좁혀
    호출한 뒤 결과를 오늘 날짜로 재필터링한다."""
    if today_only and "today_only" in inspect.signature(mod.run).parameters:
        return mod.run(since_year, since_month, today_only=True)

    y = date.today().year if today_only else since_year
    m = date.today().month if today_only else since_month
    items, block_info = mod.run(y, m)

    if today_only and items:
        today_str = date.today().isoformat()
        items = [it for it in items if (it.get("publish_date") or "") == today_str]

    return items, block_info


def run_crawler(since_year=2026, since_month=1, only=None, progress_cb=None, today_only=False):
    """
    기관별로 수집이 끝나는 즉시 그 결과를 저장한다(부분 저장).
    전체가 다 끝나야만 저장하는 방식이면, 뒤쪽 기관에서 타임아웃/오류가 났을 때
    앞서 끝난 기관들의 데이터까지 통째로 사라지므로 이를 방지하기 위함이다.

    progress_cb(agency_key, status_str) 를 넘기면 기관 처리 직후 호출된다
    (Streamlit 쪽에서 진행상황을 실시간으로 보여줄 때 사용).
    """
    targets = only or AUTO_AGENCIES
    summary = {}
    excerpt_engine = ExcerptSummarizer()

    for key in targets:
        # Start pessimistically: interrupted, partial and failed checks must not
        # retain the previous successful state. Do not persist exception text.
        if key == "mdsap" and not today_only:
            _write_mdsap_status("error")
        try:
            mod = importlib.import_module(f"collectors.{key}")
        except Exception as e:
            msg = f"모듈 오류: {e}"
            print(f"[ERROR] {key} 모듈 로드 실패: {e}")
            summary[key] = msg
            if progress_cb:
                progress_cb(key, msg)
            continue

        t0 = time.time()
        sources = None
        try:
            if key == "mdsap" and callable(getattr(mod, "run_detailed", None)):
                items, block_info, sources = mod.run_detailed(since_year, since_month, today_only=today_only)
            else:
                items, block_info = _run_agency(mod, since_year, since_month, today_only)
        except Exception as e:
            msg = "실행 오류: 수집기 예외" if key == "mdsap" else f"실행 오류: {e}"
            print(f"[ERROR] {key} 실행 실패: {'수집기 예외' if key == 'mdsap' else str(e)}")
            summary[key] = msg
            if progress_cb:
                progress_cb(key, msg)
            continue
        elapsed = time.time() - t0

        if key in {"fda", "mhra", "mdsap"} and items:
            old_by_key = {(x.get("publisher"), x.get("doc_no")): x for x in load_regulations()}
            # Newest first, but reserve capacity for the other target agencies.
            agency_start = excerpt_engine.calls
            other_targets = len({x for x in targets if x in {"fda", "mhra", "mdsap"}} - {key})
            limit = 30 if not other_targets else 10
            for item in sorted(items, key=lambda x: x.get("change_date") or x.get("revision_date") or x.get("publish_date") or "", reverse=True):
                original_max = excerpt_engine.max_calls
                excerpt_engine.max_calls = min(original_max, agency_start + limit)
                updated = excerpt_engine.process(item, old_by_key.get((item.get("publisher"), item.get("doc_no"))))
                excerpt_engine.max_calls = original_max
                item.clear()
                item.update(updated)

        if key == "mdsap" and (block_info is not None or (not today_only and not items)):
            if items:
                upsert_regulations(items)
            if not today_only:
                _write_mdsap_status("error", sources)
            msg = "수집 실패 또는 부분 수집 (상세 내용은 실행 로그 확인)"
            summary[key] = msg
            print(f"[ERROR] {key}: {msg}")
            print(f"[ERROR] {key} 상세: {_mdsap_public_reasons(getattr(block_info, 'error', None))}")
            if progress_cb:
                progress_cb(key, msg)
            continue

        if block_info is not None:
            if getattr(block_info, "robots_disallowed", False):
                msg = "robots.txt 차단"
                print(f"[SKIP] {key}: {block_info.error}")
                summary[key] = msg
                if progress_cb:
                    progress_cb(key, msg)
                continue
            if getattr(block_info, "blocked", False):
                msg = "접속 차단"
                print(f"[BLOCKED] {key}: {block_info.error}")
                summary[key] = msg
                if progress_cb:
                    progress_cb(key, msg)
                continue
            if getattr(block_info, "ok", None) is False:
                if items:
                    upsert_regulations(items)
                msg = f"수집 실패: {getattr(block_info, 'error', None) or '원인 미확인'}"
                print(f"[ERROR] {key}: {msg}")
                summary[key] = msg
                if progress_cb:
                    progress_cb(key, msg)
                continue

        # 이 기관 결과를 즉시 저장 (부분 저장)
        if items:
            upsert_regulations(items)

        if key == "mdsap" and not today_only:
            _write_mdsap_status("ok", sources)
        msg = f"{len(items)}건 수집 ({elapsed:.0f}초)"
        if key in {"fda", "mhra", "mdsap"}:
            incomplete = sum(1 for item in items if item.get("summary_status") == "summary_unavailable" or item.get("summary_retained_stale") is True)
            if incomplete:
                msg += f"; 요약 미완료 {incomplete}건"
        summary[key] = msg
        print(f"[OK] {key}: {msg}")
        if progress_cb:
            progress_cb(key, msg)

    saved = load_regulations()

    # GEMINI_API_KEY 등이 있는 실행에서는, 키 없이 규칙기반 발췌로 저장된 항목을
    # 가장 최신 문서부터 AI 요약으로 업그레이드한다. 할당량이 모자라면 최신 항목까지
    # 반영된 상태로 멈추고 나머지는 다음 실행에서 이어서 처리한다.
    if not today_only:
        report = upgrade_rule_based_summaries(saved)
        if report.get("candidates"):
            message = upgrade_summary_message(report)
            print(f"[summary-upgrade] {message}")
            summary["ai_summary"] = message

    print("\n=== 수집 요약 ===")
    for k, v in summary.items():
        print(f"  {k:16s}: {v}")
    print(f"\n총 {len(saved)}건 저장 완료 → data/regulations.json")
    return saved, summary


def run_crawler_module(agency_key: str, since_year=2026, since_month=1):
    """단일 기관만 재실행할 때 사용."""
    return run_crawler(since_year, since_month, only=[agency_key])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2026-01", help="YYYY-MM 형식, 기본 2026-01")
    parser.add_argument("--only", nargs="*", default=None)
    parser.add_argument("--today-only", action="store_true", help="오늘 게시된 항목만 빠르게 조회")
    args = parser.parse_args()
    y, m = args.since.split("-")
    run_crawler(int(y), int(m), only=args.only, today_only=args.today_only)
