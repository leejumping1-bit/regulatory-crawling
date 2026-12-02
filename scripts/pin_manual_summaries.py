"""수동으로 반영한 요약·판정을 고정(summary_pinned)한다.

매일 도는 `scheduled_crawl.yml` 은 2026-01부터 전체를 다시 훑어 같은 문서를 upsert하기
때문에, 사람이 확인해 넣은 요약이 다음 자동 수집에서 덮일 수 있다. 이 스크립트는 그런
항목에 `summary_pinned: true` 와 고정 사유·기준일을 남겨, `collectors.store` 의
`_apply_summary_pin()` 이 재수집 결과 대신 기존 값을 유지하게 한다.

사용법:
    python scripts/pin_manual_summaries.py --dry-run   # 변경 예정만 출력
    python scripts/pin_manual_summaries.py             # data/regulations.json 에 반영

이미 고정된 항목은 고정 시각을 새로 쓰지 않는다(멱등). 요약을 다시 손본 뒤에는
`--repin` 으로 고정 시각과 재검토 표시를 갱신한다.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from collectors.store import load_regulations, pin_summary, save_regulations  # noqa: E402

# (publisher, doc_no, 고정 사유)
PINS = [
    ("MFDS (Korea)", "총리령 제2127호",
     "총리령 제2127호 수동 반영: 국가법령정보센터 개정문 기반 요약·시행일(2026-07-01)"),
    ("MFDS (Korea)", "총리령 제2155호",
     "총리령 제2155호 수동 반영: 개정이유·주요내용 발췌 요약(원문 재추출 불가)"),
    ("MFDS (Korea)", "대통령령 제36445호",
     "대통령령 제36445호 수동 반영: 개정이유·주요내용 발췌 요약(원문 재추출 불가)"),
    ("MFDS (Korea)", "제2026-283호", "행정예고 요약 수동 재추출(푸터 안내문 → 개정이유·의견제출)"),
    ("MFDS (Korea)", "제2026-282호", "행정예고 요약 수동 재추출(푸터 안내문 → 개정이유·의견제출)"),
    ("MFDS (Korea)", "제2026-236호", "행정예고 요약 수동 재추출(푸터 안내문 → 개정이유·의견제출)"),
    ("MFDS (Korea)", "제2026-172호", "입법예고 요약 수동 재추출(푸터 안내문 → 개정이유·의견제출)"),
    ("MFDS (Korea)", "제2026-167호", "행정예고 요약 수동 재추출(푸터 안내문 → 개정이유·의견제출)"),
    ("MFDS (Korea)", "제2026-159호", "행정예고 요약 수동 재추출(푸터 안내문 → 개정이유·의견제출)"),
    ("MHRA (UK)", "MHRA-088ac07be69f76a1a3661e50",
     "MHRA 'Regulating medical devices in the UK' 요약 수동 정비(구 #262 자리표시자 교체)"),
]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="저장하지 않고 대상만 확인")
    parser.add_argument("--repin", action="store_true", help="이미 고정된 항목도 고정 시각을 갱신")
    args = parser.parse_args(argv)

    items = load_regulations()
    by_key = {(item.get("publisher"), item.get("doc_no")): item for item in items}
    pinned, skipped = [], []
    for publisher, doc_no, note in PINS:
        item = by_key.get((publisher, doc_no))
        if item is None:
            skipped.append(("없음", publisher, doc_no))
            continue
        if item.get("summary_pinned") is True and not args.repin:
            skipped.append(("이미 고정", publisher, doc_no))
            continue
        before = len(str(item.get("summary") or ""))
        pin_summary(item, note=note)
        pinned.append((item.get("no"), publisher, doc_no, before))

    if not args.dry_run and pinned:
        save_regulations(items)

    print(f"{'[dry-run] ' if args.dry_run else ''}고정 {len(pinned)}건, 건너뜀 {len(skipped)}건")
    for no, publisher, doc_no, length in pinned:
        print(f"  + No.{no} {publisher} / {doc_no} (요약 {length}자 유지)")
    for reason, publisher, doc_no in skipped:
        print(f"  - {reason}: {publisher} / {doc_no}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
