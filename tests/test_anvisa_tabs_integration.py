import json
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('filename', ['app.py', 'employee_app.py'])
def test_anvisa_candidate_in_details_tab_marks_failed_revalidation(monkeypatch, filename):
    st.cache_data.clear()
    item = {'no': 302, 'title': 'RDC 751', 'publisher': 'ANVISA (Brazil)', 'doc_no': 'RDC 751/2022', 'search_month': '2022-09', 'summary': 'Reference', 'url': 'https://www.gov.br/anvisa/en/example.pdf', 'anvisa_comparison': {'detected_at': '2026-01-01', 'snippets': [{'before': 'old wording', 'after': 'new wording'}]}}
    def request(self, method, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps([item] if url.endswith('regulations.json') else {'status': 'error', 'checked_at': '2026-01-01T00:00:00+00:00'}).encode()
        return response
    monkeypatch.setattr(requests.sessions.Session, 'request', request)
    app = AppTest.from_file(str(ROOT / filename), default_timeout=30).run()
    assert not app.exception
    details_tabs = [tab for tab in app.tabs if tab.label.startswith('03.')]
    assert len(details_tabs) >= 1
    details = details_tabs[0]
    assert any('old wording' in x.value for x in details.text)
    assert any('new wording' in x.value for x in details.text)
    assert any('최신 여부 미확인' in x.value for x in details.caption)
    assert any('발췌 표시' in x.value and '생략' in x.value for x in details.caption)
