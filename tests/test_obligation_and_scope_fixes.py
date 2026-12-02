"""★(제조업체 의무) 판정·범위(scope) 로직 보강 회귀 테스트.

- MDCG 제목의 단일 IVD/MDR 신호가 본문 인용보다 우선하는지(#76)
- 한국어 "의무가 발생", "~야 하는" 표현(#143, #227)
- 영어 면제·부정 표현, 목적어 위치의 제조업체, 2인칭 지침 제목 게이팅
- FDA 연방관보 원문에서 ★를 계산하고 스냅샷을 남기는지
- MHRA 페이지 본문을 실행당 URL 1회만 받아 ★를 계산하는지
"""
from types import SimpleNamespace

from collectors import fda, mhra
from collectors.summarizer import guess_manufacturer_obligation, guess_scope


# --- scope ------------------------------------------------------------------

def test_title_only_ivd_signal_beats_mdr_citation_in_body():
    title = ("MDCG 2020-16 rev.5: Guidance on Classification Rules for in vitro Diagnostic "
             "Medical Devices under Regulation (EU) 2017/746")
    body = "This guidance refers to Regulation (EU) 2017/745 (MDR) where relevant. " * 3
    assert guess_scope(body, title=title, publisher="MDCG (EU)") == "체외진단 의료기기"
    assert guess_scope(title + " " + body, title=title, publisher="MDCG (EU)") == "체외진단 의료기기"


def test_title_only_mdr_signal_beats_ivd_citation_in_body():
    title = "New guidance document MDCG 2026-7 on PSUR evaluation for Eudamed (MDR)"
    body = "In vitro diagnostic devices are out of scope of this guidance document."
    assert guess_scope(body, title=title, publisher="MDCG (EU)") == "MDR"


def test_title_with_both_signals_stays_comprehensive():
    title = "Monitoring of Notified Bodies: new MDR and IVDR reports"
    assert guess_scope("Body text", title=title, publisher="MDCG (EU)") == "종합"


# --- 한국어 의무 표현 ---------------------------------------------------------

def test_korean_obligation_arising_phrase_is_detected():
    body = "제조업체에게 새로운 시판 후 조사 의무가 발생한다."
    assert guess_manufacturer_obligation("고시 개정", body) is True


def test_korean_relative_clause_duty_is_detected():
    body = ("의료기기 제조업자 및 수입업자가 인허가 전 제조 및 품질관리체계 적합성 "
            "심사를 받아야 하는 경우가 있다.")
    assert guess_manufacturer_obligation("의료기기법 시행령", body) is True


# --- 영어 면제·부정·목적어 -----------------------------------------------------

def test_english_exemption_phrases_are_not_obligations():
    for body in (
        "Manufacturers no longer have to notify the authority of the change.",
        "Manufacturers are no longer required to keep the record.",
        "The new framework will no longer be required for manufacturers.",
        "This measure is intended to decrease regulatory burden for manufacturers.",
    ):
        assert guess_manufacturer_obligation("Notice", body) is False


def test_manufacturer_as_object_of_authority_duty_is_not_flagged():
    for body in (
        "The notified body shall inform the manufacturer of the decision.",
        "The notified body shall provide the certificate to the manufacturer.",
        "The competent authority must issue guidance for the manufacturer.",
    ):
        assert guess_manufacturer_obligation("Notice", body) is False


def test_second_person_duty_requires_manufacturer_guidance_title():
    body = "You must report serious incidents within 15 days of becoming aware."
    assert guess_manufacturer_obligation("Vigilance guidance for manufacturers", body) is True
    assert guess_manufacturer_obligation("Vigilance newsletter", body) is False


# --- FDA --------------------------------------------------------------------

def _fr_document(**overrides):
    value = {
        "document_number": "2026-12345",
        "title": "Quality Management System; Technical Amendment",
        "type": "Rule",
        "action": "Final rule.",
        "publication_date": "2026-04-01",
        "effective_on": None,
        "html_url": "https://www.federalregister.gov/documents/2026/04/01/2026-12345/example",
        "abstract": "Official abstract.",
        "raw_text_url": "https://www.federalregister.gov/documents/full_text/text/2026/04/01/2026-12345.txt",
        "agencies": [{"slug": "food-and-drug-administration"}],
    }
    value.update(overrides)
    return value


def test_fda_sets_star_and_saves_snapshot_from_fetched_full_text(monkeypatch):
    saved = {}
    monkeypatch.setattr(
        fda, "federal_register_fetch",
        lambda url: SimpleNamespace(ok=True, text=__import__("json").dumps(
            {"count": 1, "total_pages": 1, "results": [_fr_document()]})),
    )
    monkeypatch.setattr(
        fda, "fetch_fr_text",
        lambda url: "Manufacturers shall maintain a quality management system for the medical device. "
            "The medical device must be safe.",
    )
    monkeypatch.setattr(fda, "save_snapshot", lambda agency, doc_no, text: saved.update(
        agency=agency, doc_no=doc_no, text=text))

    items = fda.discover_federal_register(2026, 1)

    assert len(items) == 1
    assert items[0]["manufacturer_obligation"] == "★"
    assert saved["agency"] == "FDA"
    assert saved["doc_no"] == "2026-12345"
    assert "quality management system" in saved["text"]


def test_fda_without_manufacturer_duty_is_not_starred(monkeypatch):
    monkeypatch.setattr(
        fda, "federal_register_fetch",
        lambda url: SimpleNamespace(ok=True, text=__import__("json").dumps(
            {"count": 1, "total_pages": 1, "results": [_fr_document()]})),
    )
    monkeypatch.setattr(
        fda, "fetch_fr_text",
        lambda url: "This notice announces a public meeting about medical devices. "
            "Comments on medical devices are welcome.",
    )
    monkeypatch.setattr(fda, "save_snapshot", lambda *a: None)

    items = fda.discover_federal_register(2026, 1)
    assert items[0]["manufacturer_obligation"] == ""


# --- MHRA -------------------------------------------------------------------

def test_mhra_fetches_each_page_once_and_sets_star(monkeypatch):
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(
            ok=True,
            text="<html><body><main><p>Manufacturers must report serious incidents.</p></main></body></html>",
            error=None,
        )

    monkeypatch.setattr(mhra, "fetch", fake_fetch)
    content = {
        "base_path": "/guidance/vigilance",
        "title": "Vigilance guidance for manufacturers",
        "first_published_at": "2026-11-01T09:00:00Z",
        "public_updated_at": "2026-11-20T09:00:00Z",
        "details": {"change_history": [
            {"public_timestamp": "2026-11-20T09:00:00Z", "note": "Updated reporting deadline."},
            {"public_timestamp": "2026-11-10T09:00:00Z", "note": "Clarified scope."},
        ]},
    }

    events = mhra.events_from_content(content, "2026-01-01", page_cache={})

    assert len(events) == 3
    assert calls == ["https://www.gov.uk/guidance/vigilance"]
    assert all(e["manufacturer_obligation"] == "★" for e in events)


def test_mhra_page_cache_is_reused_across_events(monkeypatch):
    calls = []
    cache = {}

    def fake_fetch(url, **kwargs):
        calls.append(url)
        return SimpleNamespace(ok=True, text="<main>No duties stated here.</main>", error=None)

    monkeypatch.setattr(mhra, "fetch", fake_fetch)
    content = {
        "base_path": "/guidance/plain",
        "title": "Guidance",
        "first_published_at": "2026-11-01T09:00:00Z",
        "details": {"change_history": [
            {"public_timestamp": "2026-11-05T09:00:00Z", "note": "First published."},
        ]},
    }

    events = mhra.events_from_content(content, "2026-01-01", page_cache=cache)
    assert len(events) == 1
    assert events[0]["manufacturer_obligation"] == ""
    assert calls == ["https://www.gov.uk/guidance/plain"]
    assert "https://www.gov.uk/guidance/plain" in cache
