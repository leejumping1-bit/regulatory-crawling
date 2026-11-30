"""The dashboard's three pages share filters but contain separate panels."""
import json
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
ITEMS = [
    dict(no=1, title='Alpha', publisher='FDA', search_month='2026-01', summary='Alpha summary', url='https://example.org/a', revision_evidence={'status': 'discovery_incomplete'}),
    dict(no=2, title='Beta', publisher='MFDS', search_month='2026-02', summary='Beta summary', url='https://example.org/b', revision_evidence={'status': 'discovery_incomplete'}),
]
LABELS = ['01. 월별 업데이트 요약 보고서', '02. 국내외 규격 및 가이던스 검토대장', '03. 업데이트 내용 요약 및 개정이력']

@pytest.mark.parametrize('filename', ['app.py', 'employee_app.py'])
def test_tabs_contain_separate_filtered_panels_and_selection(monkeypatch, filename):
    st.cache_data.clear()
    def request(self, method, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(ITEMS if url.endswith('regulations.json') else {'status': 'ok'}).encode()
        return response
    monkeypatch.setattr(requests.sessions.Session, 'request', request)
    app = AppTest.from_file(str(ROOT / filename), default_timeout=30).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == LABELS
    report, ledger, details = app.tabs
    assert any('monthly-report' in x.value and 'Alpha' in x.value and 'Beta' in x.value for x in report.markdown)
    assert any('reg-table' in x.value and 'Alpha' in x.value and 'Beta' in x.value for x in ledger.markdown)
    assert any('개정 이력' in x.value and '04' not in x.value for x in details.markdown)
    assert len(details.selectbox) == 1
    details.selectbox[0].select(2).run()
    assert any('Beta summary' in x.value for x in app.tabs[2].markdown)
    app.selectbox[0].select('2026-01').run()
    app.selectbox[1].select('FDA').run()
    assert not app.exception
    assert any('Alpha' in x.value and 'Beta' not in x.value for x in app.tabs[0].markdown if 'monthly-report' in x.value)
    assert any('Alpha' in x.value and 'Beta' not in x.value for x in app.tabs[1].markdown if 'reg-table' in x.value)
    assert app.tabs[2].selectbox[0].value == 1
    assert app.get('download_button')
