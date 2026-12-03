"""01 월별 업데이트 요약 보고서에 영문으로 노출되는 요약을 한국어로 채운다.

왜 필요한가:
  GEMINI_API_KEY 없이 수집된 항목은 규칙기반 요약이 영문 원문 문장을 그대로 담고
  있었다. 보고서를 다른 직원도 보기 때문에 「요약내용」이 영문이면 읽기 어렵다.

동작:
  1. data/regulations.json 전체에서 monthly_summary_excerpts() 결과가 한글이 아닌
     항목(영문만 있는 요약)을 찾는다.
  2. 저장된 공식 원문(summary_source.text)이나 문서 스냅샷을 근거로 summarize()를
     다시 돌려 한국어 요약을 만든다. (GEMINI_API_KEY가 있으면 AI 요약, 없으면
     번역 기반 규칙요약)
  3. 한국어로 확인된 항목만 교체하고, 자동 수집이 영문으로 되돌리지 않도록
     summary/ summary_status를 고정(summary_pinned)한다.

사용:
  python scripts/backfill_korean_summaries.py --dry-run
  python scripts/backfill_korean_summaries.py --apply
  python scripts/backfill_korean_summaries.py --apply --no-pin
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from app_logic import is_korean_passage, monthly_summary_excerpts  # noqa: E402
from collectors import summarizer  # noqa: E402
from collectors.store import (  # noqa: E402
    load_previous_snapshot,
    load_regulations,
    pin_summary,
    save_regulations,
)

PIN_FIELDS = ("summary", "summary_status")
PIN_NOTE = "영문으로 노출되던 요약을 공식 원문 기준 한국어 요약으로 보완"


def report_text(item):
    excerpts, _ = monthly_summary_excerpts(item.get("summary"))
    return " ".join(excerpts).strip()


def needs_korean(item):
    text = report_text(item)
    if not text:
        return bool(str(item.get("summary") or "").strip())
    return not is_korean_passage(text) or not re.search("[가-힣]", text)


def source_text(item):
    """공식 원문 후보: 저장된 발췌 → 문서 스냅샷 → 원문 링크 본문."""
    source = item.get("summary_source")
    if isinstance(source, dict):
        text = source.get("text")
        if isinstance(text, str) and len(text.strip()) >= 200:
            return text.strip(), f"summary_source:{source.get('type') or 'text'}"
    snapshot = load_previous_snapshot(item.get("publisher") or "", item.get("doc_no") or "")
    if isinstance(snapshot, str) and len(snapshot.strip()) >= 200:
        return snapshot.strip(), "snapshot"
    return None, None


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="결과를 data/regulations.json에 저장")
    parser.add_argument("--dry-run", action="store_true", help="결과만 출력")
    parser.add_argument("--no-pin", action="store_true", help="summary_pinned 처리하지 않음")
    parser.add_argument("--only", nargs="*", type=int, default=None, help="지정한 No.만 처리")
    args = parser.parse_args(argv)

    items = load_regulations()
    targets = [item for item in items if needs_korean(item)]
    if args.only:
        targets = [item for item in targets if item.get("no") in set(args.only)]
    print(f"[backfill] 대상 {len(targets)}건")

    changed = 0
    previewed = 0
    for item in targets:
        text, origin = source_text(item)
        if not text:
            print(f"[skip] No.{item.get('no')}: 근거 원문 없음 ({item.get('title', '')[:60]})")
            continue
        summary = summarizer.summarize(item.get("title") or "", text)
        body = report_text({"summary": summary})
        if not body or not re.search("[가-힣]", body) or not is_korean_passage(body):
            print(f"[fail] No.{item.get('no')}: 한국어 요약 확인 실패 ({origin})")
            continue
        print("=" * 78)
        print(f"No.{item.get('no')} [{item.get('publisher')}] {item.get('title')}")
        print(f"근거: {origin}")
        print(summary)
        previewed += 1
        if args.apply:
            item["summary"] = summary
            item["summary_status"] = "source_extracted"
            item["summary_source"] = item.get("summary_source") or {}
            if not isinstance(item["summary_source"], dict):
                item["summary_source"] = {}
            item["summary_source"].setdefault("type", "official_document_excerpt")
            item["summary_source"].setdefault("url", item.get("url"))
            if not args.no_pin:
                pin_summary(item, note=PIN_NOTE, fields=PIN_FIELDS)
            changed += 1

    if args.apply and changed:
        save_regulations(items)
        print(f"[backfill] {changed}건 저장 완료 → data/regulations.json")
    elif not args.apply:
        print(f"[backfill] 미리보기 {previewed}건 (--apply 로 저장)")
    return changed


if __name__ == "__main__":
    main()
