"""The 종합 tab is the master ledger: every item, newest document (highest No.) first."""
import json
import re
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from app_logic import filter_by_tab, sort_for_ledger, tab_counts
from collectors.applicability import VIEW_GENERAL, VIEW_TAEWOONG

ROOT = Path(__file__).resolve().parents[1]
# Non-contiguous ledger numbers: the tab must keep the canonical No. and its
# descending (newest first) ledger order.
ITEMS = [
    dict(no=9, title='General reference list', publisher='FDA (US)', search_month='2026-02',
         summary='Gamma summary', url='https://example.org/c',
         revision_evidence={'status': 'discovery_incomplete'},
         view_tab='general', doc_category='대장/참고'),
    dict(no=3, title='Endoscopic stent guidance', publisher='MFDS (Korea)', search_month='2026-01',
         summary='Alpha summary', url='https://example.org/a',
         revision_evidence={'status': 'discovery_incomplete'},
         view_tab='taewoong', doc_category='수평규격/QMS'),
    dict(no=21, title='In vitro diagnostic regulation', publisher='MDCG (EU)', search_month='2026-03',
         summary='Delta summary', url='https://example.org/d',
         revision_evidence={'status': 'discovery_incomplete'},
         view_tab='general', doc_category='수평규격/QMS'),
]
PANELS = ['01. 월별 업데이트 요약 보고서', '02. 국내외 규격 및 가이던스 검토대장', '03. 업데이트 내용 요약 및 개정이력']


def test_general_tab_selection_contains_every_item_in_no_order():
    selection = filter_by_tab(ITEMS, VIEW_GENERAL)
    # 대장 맨 아래가 1번이므로 최신(가장 큰 번호) 문서가 맨 위에 온다.
    assert [item['no'] for item in selection] == [21, 9, 3]
    assert len(selection) == len(ITEMS)
    assert tab_counts(ITEMS) == {VIEW_TAEWOONG: 1, VIEW_GENERAL: 3}


def test_sort_for_ledger_keeps_rows_without_numbers_last():
    rows = [dict(no=None, title='missing'), dict(no=2, title='two'), dict(no=1, title='one')]
    assert [row['title'] for row in sort_for_ledger(rows)] == ['two', 'one', 'missing']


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


@pytest.mark.parametrize('filename', ['app.py', 'employee_app.py'])
def test_general_tab_counts_all_items_and_lists_them_in_order(monkeypatch, filename):
    app = _run(monkeypatch, filename)
    labels = [tab.label for tab in app.tabs]
    assert labels[0] == '태웅메디칼 (1건)'
    assert labels[1:4] == PANELS
    assert labels[4] == '종합 (태웅 외 제품 포함) (3건)'
    assert labels[5:] == PANELS

    general_ledger = '\n'.join(m.value for m in app.tabs[6].markdown)
    assert 'Endoscopic stent guidance' in general_ledger
    assert 'General reference list' in general_ledger
    assert 'In vitro diagnostic regulation' in general_ledger
    # No. cells keep the canonical ledger numbers, descending, without rewriting them.
    numbers = [int(value) for value in re.findall(r'<td>(\d+)</td>', general_ledger)]
    assert numbers[:3] == [21, 9, 3]

    details = app.tabs[7]
    options = list(details.selectbox[0].options)
    assert len(options) == 3
    assert options[0].startswith('No. 21') and options[1].startswith('No. 9')
    assert details.selectbox[0].value == 21


@pytest.mark.parametrize('filename', ['app.py', 'employee_app.py'])
def test_taewoong_tab_still_shows_only_its_items(monkeypatch, filename):
    app = _run(monkeypatch, filename)
    taewoong_ledger = '\n'.join(m.value for m in app.tabs[2].markdown)
    assert 'Endoscopic stent guidance' in taewoong_ledger
    assert 'General reference list' not in taewoong_ledger
    assert 'In vitro diagnostic regulation' not in taewoong_ledger
    taewoong_captions = '\n'.join(c.value for c in app.tabs[2].caption)
    assert '종합 탭 전체 대장 기준 번호' in taewoong_captions
