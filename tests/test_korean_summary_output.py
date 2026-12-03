"""eNews 본문 요약과 01 보고서 요약내용의 한국어 노출 보장.

- 첨부 PDF가 없는 eNews 상세 페이지는 페이지 본문을 요약 근거로 쓴다(#216).
- 규칙기반 fallback은 영문 원문 문장을 그대로 붙이지 않고 한국어로 요약한다.
- 01 월별 업데이트 요약 보고서에는 영문 원문 발췌가 나오지 않는다(#210).
"""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from app_logic import monthly_report_html, monthly_summary_excerpts
from collectors import mdcg, summarizer

ROOT = Path(__file__).resolve().parents[1]
ENEWS_URL = "https://ec.europa.eu/newsroom/sante/newsletter-archives/81351"
ENEWS_TITLE = "EU-Singapore: Working arrangement signed for greater collaboration on public health"
ARTICLE = (
    "<html><body><nav>Menu</nav><main><h1>EU-Singapore: Working arrangement signed</h1>"
    "<p>DG SANTE and the European Medicines Agency have signed a working arrangement with the "
    "Health Sciences Authority of Singapore to facilitate collaboration and exchange of information "
    "on medicines and medical devices.</p>"
    "<p>Key areas for cooperation include information exchange on product safety, efficacy, quality "
    "and policy development, observer participation in scientific committees, and training programmes.</p>"
    "</main><footer>Subscribe</footer></body></html>"
)


def test_enews_page_body_is_used_when_no_pdf_attachment(monkeypatch):
    monkeypatch.setattr(mdcg, "fetch", lambda *a, **k: SimpleNamespace(ok=True, text=ARTICLE, error=None))
    monkeypatch.setattr(mdcg, "fetch_binary", lambda url: pytest.fail("PDF가 없으면 내려받지 않는다"))

    body, status = mdcg._fetch_detail(ENEWS_URL, ENEWS_TITLE)

    assert status.startswith("OK (웹페이지 본문)")
    assert "Health Sciences Authority of Singapore" in body
    assert "Subscribe" not in body


def test_mdcg_run_marks_web_extracted_and_summarizes(monkeypatch):
    candidate = {"title": ENEWS_TITLE, "url": ENEWS_URL, "pub_date": "2026-11-11", "source": "scoped"}
    monkeypatch.setattr(mdcg, "_crawl_feed", lambda *a, **k: ([candidate], None))
    monkeypatch.setattr(mdcg, "_crawl_endorsed_index", lambda *a, **k: [])
    monkeypatch.setattr(mdcg, "fetch", lambda *a, **k: SimpleNamespace(ok=True, text=ARTICLE, error=None))
    monkeypatch.setattr(mdcg, "load_previous_snapshot", lambda *a, **k: None)
    monkeypatch.setattr(mdcg, "save_snapshot", lambda *a, **k: None)
    monkeypatch.setattr(mdcg, "summarize", lambda title, body: "[핵심 내용] 페이지 본문을 요약했습니다.")

    items, error = mdcg.run(2026, 11)

    assert error is None and len(items) == 1
    item = items[0]
    assert item["summary_status"] == "web_extracted"
    assert item["summary"] == "[핵심 내용] 페이지 본문을 요약했습니다."
    assert item["summary_source"]["type"] == "web_page_text"
    assert "요약 오류" not in item["summary"]


def test_rule_based_summary_of_english_body_is_korean(monkeypatch):
    body = (
        "All medical devices, including in vitro diagnostic devices, must be registered with the MHRA "
        "before they can be placed on the market in Great Britain. "
        "You must ensure all information registered with the MHRA is accurate and up to date."
    )

    def fake_translate(text):
        return "영국 시장에 출시하기 전에 모든 의료기기를 MHRA에 등록해야 하며, 등록 정보는 최신으로 유지해야 합니다."

    monkeypatch.setattr(summarizer, "translate_to_korean", fake_translate)
    summary = summarizer._rule_based_summary("Register medical devices", body)

    assert "[원문 핵심 번역]" in summary
    assert "All medical devices" not in summary
    assert summarizer.is_korean_text(summary.split("[핵심 내용]")[1].splitlines()[0])


def test_rule_based_summary_without_translation_never_copies_english(monkeypatch):
    monkeypatch.setattr(summarizer, "translate_to_korean", lambda text: "")
    body = (
        "All medical devices, including in vitro diagnostic devices, must be registered with the MHRA "
        "before they can be placed on the market in Great Britain. The manufacturer must keep the "
        "registration information accurate and up to date."
    )
    summary = summarizer._rule_based_summary("Register medical devices", body)

    assert "All medical devices" not in summary
    assert summarizer.is_korean_text(summary)
    assert "핵심 내용" in summary


def test_english_only_summary_is_not_shown_in_monthly_report():
    item = {
        "no": 9998, "publisher": "MHRA (UK)", "title": "Example",
        "publish_date": "2026-11-05", "search_month": "2026-11",
        "summary": "[핵심 내용] Patient experience should be central to regulatory decisions.",
    }
    assert monthly_summary_excerpts(item["summary"])[0] == []

    html = monthly_report_html([item], "전체", "전체")
    excerpts = re.findall(r'monthly-excerpt">(.*?)</span>', html, re.S)
    assert excerpts == []
    assert "한글 요약이 아직 없습니다" in html


def test_all_stored_summaries_report_in_korean():
    items = json.loads((ROOT / "data/regulations.json").read_text(encoding="utf-8"))
    assert len(items) >= 224
    offenders = []
    for item in items:
        summary = str(item.get("summary") or "").strip()
        if not summary:
            continue
        excerpts, _ = monthly_summary_excerpts(summary)
        text = " ".join(excerpts)
        if not excerpts or not re.search("[가-힣]", text):
            offenders.append((item.get("no"), item.get("publisher"), item.get("title")))
    assert offenders == []


def test_monthly_report_html_has_no_english_excerpt_for_real_data():
    items = json.loads((ROOT / "data/regulations.json").read_text(encoding="utf-8"))
    html = monthly_report_html(items, "전체", "전체")
    excerpts = re.findall(r'monthly-excerpt">(.*?)</span>', html, re.S)
    assert excerpts
    english_only = [text for text in excerpts if not re.search("[가-힣]", text)]
    assert english_only == []
