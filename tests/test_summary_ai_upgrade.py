"""한줄 요약(핵심사항) 표시와 규칙기반 → AI 요약 자동 업그레이드 검증."""
import json
import re
from pathlib import Path

import pytest

from app_logic import (
    extract_core_content,
    monthly_summary_excerpts,
    summary_headline,
    summary_kind,
)
from collectors import summarizer
from collectors import summary_upgrade

ROOT = Path(__file__).resolve().parents[1]

BOILERPLATE = "아래 내용은 원문에서 규제·적용·개정과 관련된 문장을 우선 추출한 결과입니다."
RULE_SUMMARY = (
    "[문서 제목] Guidance on technical documentation\n"
    f"[핵심 내용] {BOILERPLATE}\n"
    "[원문 핵심 발췌]\n"
    "  - The notified body shall assess the manufacturer's technical documentation.\n"
    "  - The manufacturer must keep the technical documentation available.\n"
    "[변경·영향 검토] 개정 시점을 확인해야 합니다.\n"
    "[확인 필요] 원문을 확인해야 합니다.\n"
    "[요약 한계] 규칙기반 fallback은 원문을 완전하게 번역하거나 법률적 의미를 확정하지 않습니다."
)

AI_SUMMARY = (
    "[문서 목적] 기술문서 평가 기준을 설명합니다.\n\n"
    "[핵심 내용]\n"
    "* 통지기관은 기술문서를 평가해야 합니다.\n"
    "* 제조업체는 기술문서를 유지해야 합니다.\n\n"
    "[적용 범위] MDR 대상 의료기기."
)

KOREAN_RULE_SUMMARY = (
    "[문서 제목] 국내 고시\n"
    f"[핵심 내용] {BOILERPLATE}\n"
    "[원문 핵심 발췌]\n"
    "  - 통지기관은 제조업체의 기술문서를 평가해야 합니다.\n"
    "[확인 필요] 원문을 확인해야 합니다.\n"
    "[요약 한계] 규칙기반 fallback은 원문을 완전하게 번역하거나 법률적 의미를 확정하지 않습니다."
)


def test_rule_based_summary_writes_korean_core_line(monkeypatch):
    body = (
        "This guidance describes the expected minimum set of elements to be documented in "
        "technical documentation assessment reports written by the notified body. "
        "The manufacturer must keep the technical documentation available to the notified body. "
        "The notified body shall assess the manufacturer's technical documentation."
    )
    translations = {
        "This guidance describes": "이 가이던스는 통지기관이 작성하는 기술문서 평가보고서에 문서화해야 하는 최소 항목을 설명합니다.",
        "The manufacturer must": "제조업체는 통지기관이 기술문서를 열람할 수 있도록 유지해야 합니다.",
        "The notified body shall": "통지기관은 제조업체의 기술문서를 평가해야 합니다.",
    }

    def fake_translate(text):
        for key, value in translations.items():
            if text.startswith(key):
                return value
        return "원문 핵심 문장을 한국어로 옮긴 내용입니다."

    monkeypatch.setattr(summarizer, "translate_to_korean", fake_translate)
    summary = summarizer._rule_based_summary("MDCG test guidance", body)
    core = summary.split("[핵심 내용]", 1)[1].splitlines()[0].strip()
    assert BOILERPLATE not in summary
    assert "아래 내용은 원문에서" not in summary
    assert core and core != "…"
    # 영문 원문 문장을 그대로 붙이지 않는다(01 보고서가 영문으로 보이던 원인).
    assert core not in body
    assert re.search("[가-힣]", core)
    assert "[원문 핵심 번역]" in summary


def test_monthly_excerpts_skip_boilerplate_and_show_change_note_first():
    summary = (
        f"[문서 제목] MHRA page\n[핵심 내용] {BOILERPLATE}\n"
        "[원문 핵심 발췌]\n  - Registration requirements differ for Northern Ireland.\n"
        "[요약 한계] 규칙기반 fallback은 원문을 완전하게 번역하거나 법률적 의미를 확정하지 않습니다.\n\n"
        "[최근 공식 변경 (2026-10-05)]\nMHRA 연락 이메일을 info@mhra.gov.uk로 변경했다."
    )
    excerpts, shortened = monthly_summary_excerpts(summary)
    joined = "\n".join(excerpts)
    assert BOILERPLATE not in joined
    assert "규칙기반 fallback" not in joined
    # 영문 원문 발췌는 01 보고서에 내보내지 않는다.
    assert "Registration requirements differ for Northern Ireland." not in joined
    # 실제 변경 사항(한국어)이 표 맨 앞에 온다.
    assert excerpts[0] == "MHRA 연락 이메일을 info@mhra.gov.uk로 변경했다."
    assert shortened


def test_extract_core_content_skips_boilerplate_notice():
    assert extract_core_content(RULE_SUMMARY) == ""
    korean_rule = KOREAN_RULE_SUMMARY
    assert extract_core_content(korean_rule).startswith(
        "통지기관은 제조업체의 기술문서를 평가해야 합니다."
    )
    assert BOILERPLATE not in extract_core_content(korean_rule)
    # AI 요약은 기존처럼 [핵심 내용]만 남긴다.
    assert extract_core_content(AI_SUMMARY).startswith("* 통지기관은 기술문서를 평가해야 합니다.")
    # 구조 표식이 없으면 빈 문자열(엑셀 계약 유지).
    assert extract_core_content("[문서 목적] x\n[적용 범위] y") == ""


def test_summary_kind_and_headline():
    assert summary_kind(AI_SUMMARY) == "ai"
    assert summary_kind(RULE_SUMMARY) == "rule_based"
    assert summary_kind("첫 줄\n둘째 줄") == "plain"
    assert summary_kind("") == "none"
    # 영문 발췌만 있는 요약은 한줄 요약으로 쓰지 않는다.
    assert summary_headline(RULE_SUMMARY) == ""
    assert summary_headline(AI_SUMMARY).startswith("통지기관은 기술문서를 평가해야 합니다.")


def _rule_item(no, date, pinned=False, search_month=None):
    return {
        "no": no,
        "publisher": "MHRA (UK)",
        "doc_no": f"MHRA-{no}",
        "title": f"Doc {no}",
        "publish_date": date,
        "search_month": search_month or date[:7],
        "summary": RULE_SUMMARY,
        "summary_pinned": True if pinned else None,
    }


def test_upgrade_processes_newest_documents_first_and_skips_pinned(monkeypatch):
    items = [
        _rule_item(1, "2026-01-05"),
        _rule_item(2, "2026-03-11"),
        _rule_item(3, "2025-11-20"),                     # 2026년 이전 → 맨 뒤
        _rule_item(4, "2026-02-01", pinned=True),        # 고정 → 제외
        _rule_item(5, "상시", search_month="상시"),        # 상시 → 맨 뒤
        dict(_rule_item(6, "2026-03-12"), summary=AI_SUMMARY),  # 이미 AI → 제외
    ]
    order = []
    saved = []

    monkeypatch.setattr(summarizer, "ai_configured", lambda: True)
    monkeypatch.setattr(summarizer, "ai_quota_exhausted", lambda: False)
    monkeypatch.setattr(summarizer, "ai_budget_available", lambda: True)
    monkeypatch.setattr(summary_upgrade, "load_previous_snapshot",
                        lambda publisher, doc_no: "Official source text " * 40)

    def fake_summarize(title, source):
        order.append(title)
        return AI_SUMMARY

    report = summary_upgrade.upgrade_rule_based_summaries(
        items, save=lambda rows: saved.append(list(rows)), summarize=fake_summarize,
        logger=lambda *_: None,
    )
    assert order == ["Doc 2", "Doc 1", "Doc 3", "Doc 5"]
    assert report["candidates"] == 4 and report["upgraded"] == 4
    assert report["order"] == [2, 1, 3, 5]
    assert items[3]["summary"] == RULE_SUMMARY  # pinned 유지
    assert items[5]["summary"] == AI_SUMMARY
    assert len(saved) == 4  # 항목마다 저장 → 중단되어도 결과 보존
    assert all(item.get("summary_upgraded_at") for item in items if item["no"] in {1, 2, 3, 5})


def test_upgrade_stops_when_quota_is_exhausted_and_keeps_done_items(monkeypatch):
    items = [_rule_item(no, f"2026-04-{no:02d}") for no in (1, 2, 3, 4)]
    saved = []
    state = {"quota": False}
    calls = []

    monkeypatch.setattr(summarizer, "ai_configured", lambda: True)
    monkeypatch.setattr(summarizer, "ai_quota_exhausted", lambda: state["quota"])
    monkeypatch.setattr(summarizer, "ai_budget_available", lambda: True)
    monkeypatch.setattr(summary_upgrade, "load_previous_snapshot",
                        lambda publisher, doc_no: "Official source text " * 40)

    def fake_summarize(title, source):
        calls.append(title)
        if len(calls) == 3:
            state["quota"] = True        # 세 번째 호출에서 429/quota 발생
            return RULE_SUMMARY
        return AI_SUMMARY

    report = summary_upgrade.upgrade_rule_based_summaries(
        items, save=lambda rows: saved.append(list(rows)), summarize=fake_summarize,
        logger=lambda *_: None,
    )
    assert report["upgraded"] == 2
    assert report["stopped"] == "quota_exhausted"
    assert report["remaining"] == 2
    assert len(saved) == 2                     # 중단 전 결과는 이미 저장됨
    assert [item["no"] for item in items if item["summary"] == AI_SUMMARY] == [3, 4]
    assert "할당량" in summary_upgrade.upgrade_summary_message(report)


def test_upgrade_reports_missing_api_key_without_touching_data(monkeypatch):
    items = [_rule_item(1, "2026-04-01")]
    monkeypatch.setattr(summarizer, "ai_configured", lambda: False)
    report = summary_upgrade.upgrade_rule_based_summaries(
        items, save=lambda rows: pytest.fail("저장하면 안 됨"), logger=lambda *_: None)
    assert report["stopped"] == "no_api_key"
    assert items[0]["summary"] == RULE_SUMMARY
    assert "GEMINI_API_KEY" in summary_upgrade.upgrade_summary_message(report)


def test_upgrade_skips_items_without_source_text(monkeypatch):
    items = [_rule_item(1, "2026-04-01")]
    monkeypatch.setattr(summarizer, "ai_configured", lambda: True)
    monkeypatch.setattr(summarizer, "ai_quota_exhausted", lambda: False)
    monkeypatch.setattr(summarizer, "ai_budget_available", lambda: True)
    monkeypatch.setattr(summary_upgrade, "load_previous_snapshot", lambda publisher, doc_no: None)
    report = summary_upgrade.upgrade_rule_based_summaries(
        items, save=lambda rows: pytest.fail("저장하면 안 됨"),
        summarize=lambda title, source: pytest.fail("원문 없이 요약하면 안 됨"),
        logger=lambda *_: None)
    assert report["skipped_no_source"] == 1 and report["upgraded"] == 0


def test_crawler_reports_ai_upgrade_line(monkeypatch, tmp_path):
    import crawler
    monkeypatch.setattr(crawler, "MDSAP_STATUS_PATH", tmp_path / "status.json")
    module = type("Module", (), {"run": staticmethod(lambda y, m: ([], None))})
    monkeypatch.setattr(crawler.importlib, "import_module", lambda _: module)
    monkeypatch.setattr(crawler, "load_regulations", lambda: [])
    monkeypatch.setattr(crawler, "upgrade_rule_based_summaries", lambda items: {
        "candidates": 3, "upgraded": 2, "skipped_no_source": 0, "failed": 0,
        "remaining": 1, "stopped": "quota_exhausted", "order": [1, 2]})
    _, report = crawler.run_crawler(only=["mdsap"])
    assert "AI 요약 업그레이드 2/3건" in report["ai_summary"]
    assert "다음 실행" in report["ai_summary"]


@pytest.mark.parametrize("filename", ["app.py", "employee_app.py"])
def test_summary_tab_shows_headline_without_boilerplate(monkeypatch, filename):
    import requests
    import streamlit as st
    from streamlit.testing.v1 import AppTest

    row = {
        "no": 1, "publisher": "MHRA (UK)", "doc_no": "MHRA-x",
        "title": "Example page", "url": "https://www.gov.uk/x",
        "search_month": "2026-04", "publish_date": "2026-04-01",
        "summary": KOREAN_RULE_SUMMARY,
    }

    class Response:
        def __init__(self, value): self.value = value
        def raise_for_status(self): pass
        def json(self): return self.value

    monkeypatch.setattr(requests, "get", lambda url, **kw: Response(
        {"status": "ok", "checked_at": "2099-01-01T00:00:00+00:00"}
        if url.endswith("mdsap_status.json") else ([row] if url.endswith("regulations.json") else {})))
    st.cache_data.clear()
    app = AppTest.from_file(str(ROOT / filename), default_timeout=30).run()
    assert not app.exception
    report = next(m.value for m in app.markdown if 'class="monthly-report"' in m.value)
    assert BOILERPLATE not in report
    assert "통지기관은 제조업체의 기술문서를 평가해야 합니다." in report
    card = next(m.value for m in app.markdown if 'class="summary-card"' in m.value)
    assert "한줄 요약 : 핵심사항" in card
    assert "summary-headline" in card
    assert BOILERPLATE not in card
    assert any("규칙기반 발췌 요약" in c.value for c in app.caption)
