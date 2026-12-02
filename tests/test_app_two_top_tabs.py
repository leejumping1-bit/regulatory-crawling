"""The dashboard has two top-level tabs; each keeps the three original panels."""
import json
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
ITEMS = [
    dict(no=1, title='Endoscopic Traction Device', publisher='FDA (US)', search_month='2026-01',
         publish_date='2026-01-10', summary='Alpha summary', url='https://example.org/a',
         revision_evidence={'status': 'discovery_incomplete'},
         view_tab='taewoong', doc_category='개별품목'),
    dict(no=2, title='Orphan in vitro diagnostic devices', publisher='MDCG (EU)', search_month='2026-02',
         publish_date='2026-02-05', summary='Beta summary', url='https://example.org/b',
         revision_evidence={'status': 'discovery_incomplete'},
         view_tab='general', doc_category='수평규격/QMS'),
]
PANELS = ['01. 월별 업데이트 요약 보고서', '02. 국내외 규격 및 가이던스 검토대장', '03. 업데이트 내용 요약 및 개정이력']


def _run(monkeypatch, filename='app.py'):
    st.cache_data.clear()

    def request(self, method, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(ITEMS if url.endswith('regulations.json') else {'status': 'ok'}).encode()
        return response

    monkeypatch.setattr(requests.sessions.Session, 'request', request)
    app = AppTest.from_file(str(ROOT / filename), default_timeout=30).run()
    assert not app.exception
    return app


def test_app_has_two_top_level_tabs_each_with_the_three_panels(monkeypatch):
    app = _run(monkeypatch)
    labels = [tab.label for tab in app.tabs]
    assert labels[0].startswith('태웅메디칼')
    assert labels[1:4] == PANELS
    assert labels[4].startswith('종합 (체외진단의료기기 포함)')
    assert labels[5:] == PANELS
    assert '태웅메디칼 (1건)' == labels[0]
    assert labels[4] == '종합 (체외진단의료기기 포함) (2건)'


def test_general_tab_includes_taewoong_items_too(monkeypatch):
    app = _run(monkeypatch)
    taewoong_ledger = '\n'.join(m.value for m in app.tabs[2].markdown)
    general_ledger = '\n'.join(m.value for m in app.tabs[6].markdown)
    assert 'Endoscopic Traction Device' in taewoong_ledger
    assert 'Orphan in vitro' not in taewoong_ledger
    # 종합 is the master ledger: Taewoong items stay in it, numbered 1..N.
    assert 'Orphan in vitro' in general_ledger
    assert 'Endoscopic Traction Device' in general_ledger
    assert '<td>1</td>' in general_ledger and '<td>2</td>' in general_ledger


def test_month_and_publisher_filters_apply_inside_each_tab(monkeypatch):
    app = _run(monkeypatch)
    app.selectbox[0].select('2026-01').run()
    assert not app.exception
    taewoong_ledger = '\n'.join(m.value for m in app.tabs[2].markdown)
    general_ledger = '\n'.join(m.value for m in app.tabs[6].markdown)
    assert 'Endoscopic Traction Device' in taewoong_ledger
    assert 'Orphan in vitro' not in general_ledger
    assert app.get('download_button')


def test_employee_app_has_the_same_two_top_level_tabs(monkeypatch):
    app = _run(monkeypatch, 'employee_app.py')
    labels = [tab.label for tab in app.tabs]
    assert labels[0] == '태웅메디칼 (1건)'
    assert labels[1:4] == PANELS
    assert labels[4] == '종합 (체외진단의료기기 포함) (2건)'
    assert labels[5:] == PANELS


def test_employee_app_general_tab_includes_taewoong_items_too(monkeypatch):
    app = _run(monkeypatch, 'employee_app.py')
    taewoong_ledger = '\n'.join(m.value for m in app.tabs[2].markdown)
    general_ledger = '\n'.join(m.value for m in app.tabs[6].markdown)
    assert 'Endoscopic Traction Device' in taewoong_ledger
    assert 'Orphan in vitro' not in taewoong_ledger
    assert 'Orphan in vitro' in general_ledger
    assert 'Endoscopic Traction Device' in general_ledger
    assert '<td>1</td>' in general_ledger and '<td>2</td>' in general_ledger


def test_employee_app_ledger_shows_doc_category(monkeypatch):
    app = _run(monkeypatch, 'employee_app.py')
    taewoong_ledger = '\n'.join(m.value for m in app.tabs[2].markdown)
    general_ledger = '\n'.join(m.value for m in app.tabs[6].markdown)
    assert '문서 분류' in taewoong_ledger and '개별품목' in taewoong_ledger
    assert '문서 분류' in general_ledger and '수평규격/QMS' in general_ledger


def test_employee_app_export_includes_tab_and_category_columns():
    source = (ROOT / 'employee_app.py').read_text()
    assert '"문서 분류": doc_category_of(item)' in source
    assert '"탭 구분": "태웅메디칼" if view_tab_of(item) == VIEW_TAEWOONG else "종합"' in source


def test_employee_app_stays_read_only(monkeypatch):
    app = _run(monkeypatch, 'employee_app.py')
    labels = [button.label for button in app.button]
    assert not any(word in label for label in labels
                   for word in ('갱신', '수집', '수정', '삭제', 'push'))
    source = (ROOT / 'employee_app.py').read_text()
    assert 'workflow_dispatch' not in source
    assert 'PERMANENT_UPDATE_WORKFLOW_URL' not in source
    assert 'collectors.store' not in source
    assert 'collectors.mfds import' not in source
    assert 'file_uploader' not in source and 'text_input' not in source
    for writer in ('save_regulations', 'upsert_regulations', 'load_regulations'):
        assert writer not in source
