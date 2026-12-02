"""태웅메디칼 맞춤 개편 — data/regulations.json 일회성 정리·복구 스크립트.

수행 내용
1. MHRA: GOV.UK 문서 URL 단위로 1행 병합(변경 이력은 change_history 메타데이터로 보존),
   홍보성 뉴스·웹편집 잡음(링크/이메일/이미지/서식/목차/페이지 순서) 제거.
2. FDA: 색소첨가물 규칙·의약품 시설등록 등 비의료기기 오탐 8건 삭제.
3. MFDS: 비의료기기 R&D 훈령(#295) 삭제, 같은 문서 중복행(URL 동일) 정리,
   푸터 내비게이션으로 깨진 초안 요약을 공고문 1~3항으로 재추출.
4. #262 'Regulating medical devices in the UK'의 LLM 자리표시자 요약을 실제 페이지
   본문 기반 요약으로 교체.
5. 전체 항목에 태웅메디칼 적용 여부(view_tab·doc_category)를 다시 부여하고 번호 재정렬.

사용법: python scripts/refresh_taewoong_upgrade.py [--dry-run]
"""
import argparse
import hashlib
import json
import os
import re
import sys
from urllib.parse import urlparse

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from collectors import mfds, mhra  # noqa: E402
from collectors.store import load_regulations, save_regulations  # noqa: E402
from collectors.summarizer import summarize  # noqa: E402
from collectors.applicability import VIEW_TAEWOONG, classify  # noqa: E402

# 색소첨가물·의약품 시설등록 등 수집기 오탐(문서번호 기준).
FDA_FALSE_POSITIVES = {
    "2026-22866",  # Color Additive Petition — International Association of Color Manufacturers
    "2026-22865",  # Color Additive Petition — Environmental Defense Fund 외
    "2026-14910",  # Orange B on frankfurter casings
    "2026-14909",  # Citrus Red No. 2 on orange skins
    "2026-06295",  # Filing of Color Additive Petition
    "2026-02314",  # Spirulina Extract
    "2026-02313",  # Beetroot Red
    "2026-14073",  # Drug Establishment Registration and Drug Listing
}

# 사이트 푸터가 요약으로 들어간 흔적.
BROKEN_MFDS_SUMMARY_MARKERS = (
    "법률 제·개정 현황",
    "해외 규정 개정 소식",
    "임상시험 규제정보",
)


def _note_of(item):
    """MHRA 행의 변경 설명(요약 마지막 줄)."""
    text = str(item.get("summary") or "").strip()
    return text.split("\n")[-1].strip()


# LLM이 원문을 못 받아 남긴 자리표시자(#262) — 변경 이력으로도 남기지 않는다.
PLACEHOLDER_MARKERS = (
    "원문 내용을 입력되지 않았습니다",
    "원문이 입력되지 않았습니다",
    "원문을 붙여넣어 주시면",
    "분석할 원문 내용을 제공해주시기 바랍니다",
    "원문 내용을 바탕으로 작성 예정",
)


def _is_placeholder(item):
    summary = str(item.get("summary") or "")
    return any(marker in summary for marker in PLACEHOLDER_MARKERS)


def _clean_title(title):
    """레거시 합성 제목에서 ' — 변경이력 업데이트 (...)' 접미사를 제거한다."""
    return re.sub(r"\s*—\s*변경이력 업데이트.*$", "", str(title or "")).strip()


def _page_doc_no(url):
    """수집기(mhra.events_from_content)와 동일한 페이지 단위 문서번호."""
    path = urlparse(url).path
    return "MHRA-" + hashlib.sha256(path.encode()).hexdigest()[:24]


def merge_mhra(items):
    """URL 단위 병합 + 홍보성 뉴스·웹편집 잡음 제거."""
    mhra_items = [x for x in items if x.get("publisher") == "MHRA (UK)"]
    others = [x for x in items if x.get("publisher") != "MHRA (UK)"]
    pages = {}
    dropped_promo = []
    for item in mhra_items:
        url = mhra.page_url(item.get("url"))
        if not url:
            others.append(item)
            continue
        if mhra.is_promotional_news(url, item.get("title")):
            dropped_promo.append((item.get("no"), item.get("title")))
            continue
        pages.setdefault(url, []).append(item)

    merged = []
    for url, rows in pages.items():
        rows.sort(key=lambda x: (x.get("change_date") or x.get("publish_date") or ""), reverse=True)
        usable = [r for r in rows if not _is_placeholder(r)]
        substantive = [r for r in usable if not mhra.is_trivial_edit(_note_of(r))]
        representative = dict((substantive or usable or rows)[0])
        history = [
            {"date": r.get("change_date") or r.get("publish_date"),
             "note": _note_of(r)}
            for r in (substantive or usable)
        ]
        trivial = [r for r in usable if mhra.is_trivial_edit(_note_of(r))]
        representative["url"] = url
        representative["doc_no"] = _page_doc_no(url)
        representative["title"] = _clean_title(representative.get("title"))
        representative["change_date"] = representative.get("change_date") or representative.get("publish_date")
        representative["search_month"] = (representative.get("change_date") or "")[:7]
        representative["change_history"] = history
        representative["change_event_count"] = len(history)
        if trivial:
            representative["trivial_edit_history"] = [
                {"date": r.get("change_date") or r.get("publish_date"), "note": _note_of(r)}
                for r in trivial
            ]
        # 한 행으로 합쳤으므로 이전 행의 개별 번호/임시 식별자는 남기지 않는다.
        representative.pop("no", None)
        merged.append(representative)
    return others + merged, dropped_promo


def align_mhra_page_summaries(items):
    """태웅메디칼 탭의 MHRA 지침 페이지는 변경 로그가 아니라 실제 문서 요약을 보여준다.

    변경 설명만 남기면 지침 문서의 성격·의무를 알 수 없다. 수집기(merge_events_by_page)와
    같은 방식으로 페이지 본문 요약 + 최근 공식 변경을 합쳐 저장한다.
    """
    updated = 0
    for item in items:
        if item.get("publisher") != "MHRA (UK)":
            continue
        if classify(item)["view_tab"] != VIEW_TAEWOONG:
            continue
        url = mhra.page_url(item.get("url"))
        body = mhra._page_body_text(url) if url else ""
        if not body:
            continue
        note = _note_of(item)
        document_summary = summarize(item.get("title") or url, body[:20000])
        item["summary"] = document_summary.rstrip() + (
            f"\n\n[최근 공식 변경 ({item.get('change_date') or '날짜 미확인'})]\n{note}" if note else ""
        )
        item["summary_source"] = {"type": "official_document_excerpt",
                                   "url": url, "text": body[:4000]}
        item["summary_status"] = "source_extracted"
        updated += 1
    return updated


def ensure_audit_metadata(items):
    """MFDS 문서 상태(초안/확정)를 비어 있는 항목까지 일관되게 채운다."""
    filled = 0
    for item in items:
        if item.get("publisher") != "MFDS (Korea)":
            continue
        if not item.get("document_status"):
            item["document_status"] = mfds._document_status(item.get("title"))
            filled += 1
    return filled


def fix_regulating_page_summary(items):
    """#262 자리표시자 요약을 실제 GOV.UK 페이지 본문 기반 요약으로 교체."""
    target = None
    for item in items:
        if item.get("publisher") == "MHRA (UK)" and mhra.page_url(item.get("url")) == \
                "https://www.gov.uk/guidance/regulating-medical-devices-in-the-uk":
            target = item
            break
    if target is None:
        return None
    body = mhra._page_body_text(target["url"])
    if not body:
        return None
    document_summary = summarize(target.get("title") or target["url"], body[:20000])
    note = _note_of(target)
    target["summary"] = document_summary.rstrip() + (
        f"\n\n[최근 공식 변경 ({target.get('change_date') or '날짜 미확인'})]\n{note}" if note else ""
    )
    target["summary_source"] = {"type": "official_document_excerpt",
                                "url": target["url"],
                                "text": body[:4000]}
    target["summary_status"] = "source_extracted"
    return target.get("doc_no")


def drop_fda_false_positives(items):
    kept, dropped = [], []
    for item in items:
        if (item.get("publisher") == "FDA (US)"
                and str(item.get("doc_no")) in FDA_FALSE_POSITIVES):
            dropped.append((item.get("doc_no"), item.get("title")))
            continue
        kept.append(item)
    return kept, dropped


def drop_mfds_non_device(items):
    kept, dropped = [], []
    for item in items:
        if (item.get("publisher") == "MFDS (Korea)"
                and (mfds.is_non_device_title(item.get("title"))
                     or "/m_212/" in str(item.get("url")))):
            dropped.append((item.get("doc_no"), item.get("title")))
            continue
        kept.append(item)
    return kept, dropped


def dedupe_mfds_by_url(items):
    """같은 상세페이지(URL)를 가리키는 MFDS 중복행을 하나로 합친다."""
    by_url = {}
    others = []
    for item in items:
        if item.get("publisher") != "MFDS (Korea)":
            others.append(item)
            continue
        url = str(item.get("url") or "")
        if not url:
            others.append(item)
            continue
        existing = by_url.get(url)
        if existing is None:
            by_url[url] = item
            continue
        # 요약이 실제 원문 추출인 행을 대표로 삼고, 문서번호는 구체적인 쪽을 유지한다.
        primary, secondary = (item, existing) if item.get("summary_status") == "source_extracted" \
            else (existing, item)
        merged = dict(primary)
        if len(str(secondary.get("doc_no") or "")) > len(str(merged.get("doc_no") or "")):
            merged["doc_no"] = secondary.get("doc_no")
        by_url[url] = merged
    return others + list(by_url.values())


def _needs_reextract(item):
    if item.get("publisher") != "MFDS (Korea)":
        return False
    summary = str(item.get("summary") or "")
    if any(marker in summary for marker in BROKEN_MFDS_SUMMARY_MARKERS):
        return True
    if summary.startswith("[요약 오류]") or not summary.strip():
        return True
    return False


def reextract_mfds_summaries(items):
    fixed, failed = [], []
    for item in items:
        if not _needs_reextract(item):
            continue
        body, doc_no_from_detail, status = mfds._fetch_detail_and_attachment(item.get("url"))
        if not body:
            failed.append((item.get("no"), item.get("title"), status))
            continue
        notice_summary = mfds._summarize_notice(item.get("title"), body, item.get("publish_date"))
        if notice_summary:
            item["summary"] = notice_summary
            excerpt = mfds._clean_notice_text(body)[:4000]
            item["summary_source"] = {
                "type": "official_document_excerpt",
                "text": excerpt,
                "url": item.get("url"),
                "sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
            }
        else:
            item["summary"] = summarize(item.get("title") or "", body)
        item["summary_status"] = "source_extracted"
        item["document_status"] = mfds._document_status(item.get("title"))
        effective = mfds._extract_effective_date(body)
        if effective:
            item["effective_date"] = effective
        fixed.append((item.get("no"), item.get("doc_no"), item.get("title")))
    return fixed, failed


def main(dry_run=False):
    items = load_regulations()
    before = len(items)

    items, dropped_promo = merge_mhra(items)
    items, dropped_fda = drop_fda_false_positives(items)
    items, dropped_mfds = drop_mfds_non_device(items)
    items = dedupe_mfds_by_url(items)
    regulating_doc_no = fix_regulating_page_summary(items)
    aligned = align_mhra_page_summaries(items)
    fixed, failed = reextract_mfds_summaries(items)
    metadata_filled = ensure_audit_metadata(items)

    print(f"총 {before}건 → {len(items)}건")
    print(f"MHRA 병합 후 남은 MHRA 행: {sum(1 for x in items if x.get('publisher') == 'MHRA (UK)')}건")
    print("삭제한 MHRA 홍보·비규제 뉴스:", len(dropped_promo))
    for no, title in dropped_promo:
        print("  -", no, title)
    print("삭제한 FDA 오탐:", len(dropped_fda))
    for doc_no, title in dropped_fda:
        print("  -", doc_no, str(title)[:90])
    print("삭제한 MFDS 비의료기기·R&D:", len(dropped_mfds))
    for doc_no, title in dropped_mfds:
        print("  -", doc_no, str(title)[:90])
    print("재추출한 MFDS 요약:", len(fixed))
    for no, doc_no, title in fixed:
        print("  -", no, doc_no, str(title)[:80])
    if failed:
        print("재추출 실패:", failed)
    print("Regulating medical devices in the UK 요약 교체:", regulating_doc_no)
    print("MHRA 지침 페이지 본문 요약 적용:", aligned)
    print("MFDS 문서 상태 보충:", metadata_filled)

    if dry_run:
        print("dry-run: 저장하지 않았습니다.")
        return
    save_regulations(items)
    saved = load_regulations()
    counts = {}
    for item in saved:
        counts[item.get("view_tab")] = counts.get(item.get("view_tab"), 0) + 1
    print("저장 완료:", len(saved), "건", counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    main(dry_run=args.dry_run)
