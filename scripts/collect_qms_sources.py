"""누락된 QMS/심사 핵심 소스 복구 수집 — FDA QMSR(21 CFR Part 820), PMDA, TGA.

수집기 수정 내용을 실제 데이터에 반영하기 위한 실행 스크립트.

* FDA: 버전 API의 최신 개정일만 보고 건너뛰던 로직을 고쳐, 대장에 Part 820 행이
  없으면 최신 개정본을 다시 받아 복구한다.
* PMDA: 제목에 연도가 없는 상시 참고 PDF와 ISO 13485 대비표까지 포함해 수집한다.
* TGA: 직접 조회가 타임아웃되면 r.jina.ai 대체 경로로 ARGMD 페이지를 수집한다.

사용법: python scripts/collect_qms_sources.py [fda|pmda|tga ...]
"""
import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from collectors import fda, pmda, tga  # noqa: E402
from collectors.store import load_regulations, upsert_regulations  # noqa: E402


def run_fda():
    items, block = fda._run_part_820(2026, 1, today_only=False)
    if block is not None:
        print("[fda] 실패:", getattr(block, "error", block))
    for item in items:
        print("[fda]", item.get("doc_no"), "|", item.get("search_month"), "|", item.get("title"))
    return items


def run_pmda():
    items, block = pmda.run(2026, 1)
    if block is not None:
        print("[pmda] 실패:", getattr(block, "error", block))
    for item in items:
        print("[pmda]", item.get("doc_no"), "|", item.get("summary_status"), "|", item.get("title")[:80])
    return items


def run_tga():
    items, block = tga.run(2026, 1)
    if block is not None:
        print("[tga] 실패:", getattr(block, "error", block))
    for item in items:
        print("[tga]", item.get("doc_no"), "|", item.get("change_date"), "| route:", item.get("collection_route"))
    return items


RUNNERS = {"fda": run_fda, "pmda": run_pmda, "tga": run_tga}


def main(targets):
    before = len(load_regulations())
    collected = []
    for key in targets:
        try:
            collected.extend(RUNNERS[key]())
        except Exception as exc:  # noqa: BLE001 - report and continue with other sources
            print(f"[{key}] 실행 오류: {exc}")
    if collected:
        upsert_regulations(collected)
    after = load_regulations()
    print(f"저장: {before}건 → {len(after)}건 (이번 수집 {len(collected)}건)")


if __name__ == "__main__":
    main(sys.argv[1:] or ["fda", "pmda", "tga"])
