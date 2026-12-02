"""The employee dashboard keeps its three pages inside each of the two top-level tabs."""
import json
from pathlib import Path

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
ITEMS = [
    dict(no=1, title='Alpha', publisher='FDA', search_month='2026-01', publish_date='2026-01-10', summary='Alpha summary', url='https://example.org/a',
         revision_evidence={'status': 'discovery_incomplete'}, view_tab='taewoong', doc_category='개별품목'),
    dict(no=2, title='Beta', publisher='MFDS', search_month='2026-02', publish_date='2026-02-10', summary='Beta summary', url='https://example.org/b',
         revision_evidence={'status': 'discovery_incomplete'}, view_tab='taewoong', doc_category='수평규격/QMS'),
]
LABELS = ['01. 월별 업데이트 요약 보고서', '02. 국내외 규격 및 가이던스 검토대장', '03. 업데이트 내용 요약 및 개정이력']
TOP_LABELS = ['태웅메디칼 (2건)', '종합 (체외진단의료기기 포함) (2건)']


def test_tabs_contain_separate_filtered_panels_and_selection(monkeypatch):
    st.cache_data.clear()
    def request(self, method, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(ITEMS if url.endswith('regulations.json') else {'status': 'ok'}).encode()
        return response
    monkeypatch.setattr(requests.sessions.Session, 'request', request)
    app = AppTest.from_file(str(ROOT / 'employee_app.py'), default_timeout=30).run()
    assert not app.exception
    labels = [tab.label for tab in app.tabs]
    assert labels[:4] == TOP_LABELS[:1] + LABELS
    assert labels[4:] == TOP_LABELS[1:] + LABELS
    report, ledger, details = app.tabs[1], app.tabs[2], app.tabs[3]
    assert any('monthly-report' in x.value and 'Alpha' in x.value and 'Beta' in x.value for x in report.markdown)
    assert any('reg-table' in x.value and 'Alpha' in x.value and 'Beta' in x.value for x in ledger.markdown)
    assert any('개정 이력' in x.value and '04' not in x.value for x in details.markdown)
    assert len(details.selectbox) == 1
    details.selectbox[0].select(2).run()
    assert any('Beta summary' in x.value for x in app.tabs[3].markdown)
    app.selectbox[0].select('2026-01').run()
    app.selectbox[1].select('FDA').run()
    assert not app.exception
    assert any('Alpha' in x.value and 'Beta' not in x.value for x in app.tabs[1].markdown if 'monthly-report' in x.value)
    assert any('Alpha' in x.value and 'Beta' not in x.value for x in app.tabs[2].markdown if 'reg-table' in x.value)
    assert app.tabs[3].selectbox[0].value == 1
    assert app.get('download_button')
