"""수동 반영(summary_pinned) 요약이 재수집에서 살아남는지 검증한다.

매일 도는 scheduled_crawl.yml 은 2026-01부터 전체를 다시 훑어 같은 문서를 upsert하므로,
사람이 확인해 넣은 요약·근거·판정이 자동 수집 결과로 덮이지 않아야 한다.
"""
import json
from pathlib import Path

import pytest

from collectors import store
from collectors.store import upsert_regulations


CURATED = {
    "publisher": "MFDS (Korea)",
    "doc_no": "총리령 제2127호",
    "title": "「의료기기법 시행규칙」 일부개정령 공포(총리령 제2127호, 2026.7.1.) 알림",
    "publish_date": "2026-07-01",
    "effective_date": "2026-07-01",
    "document_status": "final",
    "manufacturer_obligation": "★",
    "url": "https://www.law.go.kr/법령/의료기기법시행규칙/(02127,20260701)",
    "summary": "[문서 목적]\n수동으로 반영한 요약입니다.",
    "summary_status": "source_extracted",
    "summary_source": {"type": "official_document_excerpt", "url": "https://www.law.go.kr/x", "text": "개정이유"},
    "revision_evidence": {"status": "revision_history", "sections": [{"quote": "제48조"}]},
    "gap_analysis": {"past_text": "개정 전", "present_text": "개정 후"},
}


def _pinned(**overrides):
    item = {**CURATED, **store.pin_summary(dict(CURATED), note="총리령 제2127호 수동 반영")}
    item.update(overrides)
    return item


def _upsert(monkeypatch, old_items, new_items):
    stored = {"items": list(old_items)}
    monkeypatch.setattr(store, "load_regulations", lambda: stored["items"])
    monkeypatch.setattr(store, "save_regulations", lambda items: stored.__setitem__("items", items) or items)
    return upsert_regulations(new_items), stored


def test_pin_stamps_metadata_and_source_date():
    item = store.pin_summary(dict(CURATED), note="수동 반영")
    assert item["summary_pinned"] is True
    assert item["summary_pinned_note"] == "수동 반영"
    assert item["summary_pinned_at"]
    assert item["summary_pinned_source_date"] == "2026-07-01"


def test_successful_recrawl_keeps_pinned_summary(monkeypatch):
    old = _pinned()
    crawl = {
        "publisher": "MFDS (Korea)",
        "doc_no": "총리령 제2127호",
        "title": old["title"],
        "publish_date": "2026-07-01",
        "url": "https://www.law.go.kr/법령/의료기기법시행규칙",
        "summary": "[문서 목적]\n자동 수집이 만든 다른 요약입니다.",
        "summary_status": "source_extracted",
        "summary_source": {"type": "official_abstract", "text": "자동 초록"},
        "effective_date": None,
        "document_status": "draft",
        "manufacturer_obligation": "",
        "revision_evidence": {"status": "discovery_incomplete"},
        "gap_analysis": {"past_text": "과거 이력 확인 실패"},
    }

    [result], _ = _upsert(monkeypatch, [old], [crawl])

    for field in store.PINNED_FIELDS:
        assert result.get(field) == old.get(field), field
    assert result["summary"] == old["summary"]
    assert result["summary_pinned"] is True
    assert result["summary_pinned_note"] == old["summary_pinned_note"]


def test_failed_recrawl_keeps_pinned_summary_and_evidence(monkeypatch):
    old = _pinned()
    crawl = {
        "publisher": "MFDS (Korea)",
        "doc_no": "총리령 제2127호",
        "title": old["title"],
        "publish_date": "2026-07-01",
        "url": old["url"],
        "summary": "",
        "summary_status": "source_unavailable",
        "effective_date": None,
        "revision_evidence": {"status": "discovery_incomplete", "detail": "원문 조회 실패"},
        "gap_analysis": {"past_text": "과거 이력 확인 실패"},
    }

    [result], _ = _upsert(monkeypatch, [old], [crawl])

    assert result["summary"] == old["summary"]
    assert result["summary_status"] == "source_extracted"
    assert result["summary_source"] == old["summary_source"]
    assert result["revision_evidence"] == old["revision_evidence"]
    assert result["gap_analysis"] == old["gap_analysis"]
    # 고정 요약을 "이전 저장본"으로 잘못 안내하지 않는다.
    assert "summary_retained_stale" not in result


def test_newer_official_revision_is_flagged_but_summary_stays(monkeypatch):
    old = _pinned()
    crawl = {
        "publisher": "MFDS (Korea)",
        "doc_no": "총리령 제2127호",
        "title": old["title"],
        "publish_date": "2026-07-01",
        "change_date": "2026-12-01",
        "url": old["url"],
        "summary": "새 개정 요약",
        "summary_status": "source_extracted",
    }

    [result], _ = _upsert(monkeypatch, [old], [crawl])

    assert result["summary"] == old["summary"]
    review = result["summary_pinned_review_needed"]
    assert review["pinned_source_date"] == "2026-07-01"
    assert review["crawl_event_date"] == "2026-12-01"
    # 같은 수집이 반복돼도 최초 감지 시각은 유지된다.
    first_seen = review["first_seen_at"]
    [again], _ = _upsert(monkeypatch, [result], [crawl])
    assert again["summary_pinned_review_needed"]["first_seen_at"] == first_seen
    # 사람이 다시 고정하면 재검토 표시는 지워진다.
    repinned = store.pin_summary(dict(again), note="재검토 완료")
    assert "summary_pinned_review_needed" not in repinned


def test_pin_survives_repeated_recrawls(monkeypatch):
    old = _pinned()
    crawl = {"publisher": "MFDS (Korea)", "doc_no": "총리령 제2127호", "title": old["title"],
             "publish_date": "2026-07-01", "url": old["url"], "summary": "자동 요약",
             "summary_status": "source_extracted", "effective_date": None}
    [once], stored = _upsert(monkeypatch, [old], [crawl])
    [twice], _ = _upsert(monkeypatch, stored["items"], [crawl])
    assert twice["summary"] == old["summary"]
    assert twice["summary_pinned"] is True
    assert twice["summary_pinned_at"] == old["summary_pinned_at"]


def test_item_level_field_override_allows_selected_updates(monkeypatch):
    old = _pinned(summary_pinned_fields=["summary"], effective_date="2026-07-01")
    crawl = {"publisher": "MFDS (Korea)", "doc_no": "총리령 제2127호", "title": old["title"],
             "publish_date": "2026-07-01", "url": "https://example.test/new",
             "summary": "자동 요약", "summary_status": "source_extracted",
             "effective_date": "2026-10-01", "manufacturer_obligation": ""}

    [result], _ = _upsert(monkeypatch, [old], [crawl])

    assert result["summary"] == old["summary"]
    assert result["effective_date"] == "2026-10-01"
    assert result["url"] == "https://example.test/new"
    assert result["summary_status"] == "source_extracted"


def test_unpinned_item_still_takes_the_new_summary(monkeypatch):
    old = dict(CURATED)
    old["summary_pinned"] = False
    crawl = dict(old, summary="자동 요약", summary_status="source_extracted")
    [result], _ = _upsert(monkeypatch, [old], [crawl])
    assert result["summary"] == "자동 요약"


def test_pin_round_trips_through_regulations_json(tmp_path, monkeypatch):
    data_path = tmp_path / "regulations.json"
    monkeypatch.setattr(store, "DATA_PATH", str(data_path))
    store.save_regulations([_pinned()])

    saved = json.loads(data_path.read_text(encoding="utf-8"))
    assert saved[0]["summary_pinned"] is True
    assert saved[0]["summary"] == CURATED["summary"]


def test_repository_curated_items_are_pinned():
    """오늘 수동 반영한 항목이 데이터에서 풀리지 않았는지 확인한다."""
    data_path = Path(__file__).resolve().parents[1] / "data" / "regulations.json"
    items = json.loads(data_path.read_text(encoding="utf-8"))
    pinned = {(item.get("publisher"), item.get("doc_no")): item for item in items if item.get("summary_pinned")}
    expected = {
        ("MFDS (Korea)", "총리령 제2127호"),
        ("MFDS (Korea)", "총리령 제2155호"),
        ("MFDS (Korea)", "대통령령 제36445호"),
        ("MFDS (Korea)", "제2026-283호"),
        ("MFDS (Korea)", "제2026-282호"),
        ("MFDS (Korea)", "제2026-236호"),
        ("MFDS (Korea)", "제2026-172호"),
        ("MFDS (Korea)", "제2026-167호"),
        ("MFDS (Korea)", "제2026-159호"),
        ("MHRA (UK)", "MHRA-088ac07be69f76a1a3661e50"),
    }
    missing = expected - set(pinned)
    assert not missing, f"고정이 풀린 항목: {sorted(missing)}"
    for key in expected:
        item = pinned[key]
        assert isinstance(item.get("summary"), str) and item["summary"].strip()
        assert item.get("summary_pinned_at")
        assert item.get("summary_pinned_note")


def test_details_panel_marks_pinned_summary_and_review(monkeypatch):
    import requests
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    app = Path(__file__).resolve().parents[1] / "app.py"
    items = [
        {"no": 1, "title": "「의료기기 제조 및 품질관리 기준」", "summary": "수동 요약",
         "publisher": "MFDS (Korea)", "publish_date": "2026-07-01", "search_month": "2026-07",
         "summary_pinned": True, "summary_pinned_note": "수동 반영",
         "summary_pinned_source_date": "2026-07-01",
         "summary_pinned_review_needed": {"pinned_source_date": "2026-07-01", "crawl_event_date": "2026-12-01"}},
        {"no": 2, "title": "「체외진단의료기기 허가·신고·심사 등에 관한 규정」", "summary": "일반 요약",
         "publisher": "MFDS (Korea)", "publish_date": "2026-08-01", "search_month": "2026-08",
         "summary_pinned": True, "summary_pinned_note": "수동 반영"},
    ]

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return items

    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: Response())
    st.cache_data.clear()
    at = AppTest.from_file(str(app), default_timeout=90).run()
    assert not at.exception
    assert "수동 반영 요약" in "\n".join(c.value for c in at.caption)
    assert "새 공식 일자" in "\n".join(w.value for w in at.warning)

