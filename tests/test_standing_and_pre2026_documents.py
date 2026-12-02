"""2026년 이전 발표·상시 문서: 고시일 없음, 월 조회 제외, 전체 조회 하단 배치.

사용자 규칙: "26년 이전 발표나 상시는 고시일에서 빼서 조회월에서 검색 안되게,
개정 업데이트일만 확인해서 전체로 검색했을 때만 하단에 뜨게."
"""
import json
import re
from pathlib import Path

import pytest
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

import app_logic
from app_logic import (
    build_month_options,
    filter_by_month,
    filter_by_tab,
    is_standing_or_pre_2026,
    ledger_publish_date,
    ledger_update_date,
    monthly_report_html,
    sort_ledger_for_display,
)
from collectors.applicability import VIEW_GENERAL

ROOT = Path(__file__).resolve().parents[1]
REAL = json.loads((ROOT / 'data' / 'regulations.json').read_text())


def _rows(html):
    """Return [(no, 고시일, 개정·업데이트일, row_html)] from a rendered ledger."""
    rows = []
    for row in html.split('<tr>')[1:]:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        if len(cells) >= 2:
            rows.append((cells[0], cells[1], cells[2] if len(cells) > 2 else '', row))
    return rows


# ---------------------------------------------------------------- month options

def test_month_options_hold_only_2026_months():
    options = build_month_options(REAL)
    assert options[0] == '전체'
    assert options[1:] == ['2026-11', '2026-10', '2026-09', '2026-08', '2026-07',
                           '2026-06', '2026-05', '2026-04', '2026-03', '2026-02', '2026-01']
    assert '상시' not in options
    assert not any(month < '2026-01' for month in options[1:])


def test_month_options_drop_buckets_that_only_hold_standing_documents():
    items = [dict(no=1, search_month='상시'), dict(no=2, search_month='2025-04', publish_date='2025-04-07'),
             dict(no=3, search_month='2026-03', publish_date='2026-03-02')]
    assert build_month_options(items) == ['전체', '2026-03']


def test_standing_bucket_is_never_a_month_option():
    items = [dict(no=1, title='상시 문서', search_month='상시'),
             dict(no=2, title='2026 공고', search_month='2026-05', publish_date='2026-05-01')]
    options = build_month_options(items)
    assert '상시' not in options
    assert filter_by_month(items, '2026-05') == [items[1]]


# ---------------------------------------------------------------- month filtering

@pytest.mark.parametrize('month', [m for m in build_month_options(REAL)[1:]])
def test_every_month_view_excludes_pre_2026_and_standing_documents(month):
    selected = filter_by_month(REAL, month)
    assert selected
    for item in selected:
        assert not is_standing_or_pre_2026(item)
        assert item['search_month'] == month
        assert item['publish_date'][:7] >= '2026-01'


def test_whole_view_keeps_every_item():
    assert filter_by_month(REAL, '전체') == REAL
    assert filter_by_month(REAL) == REAL


def test_pre_2026_and_standing_count_matches_the_data():
    standing = [item for item in REAL if is_standing_or_pre_2026(item)]
    assert {item['no'] for item in standing} == {
        3, 6, 9, 34, 62, 68, 78, 79, 80, 83, 96, 117, 139, 164, 167, 185, 187,
        190, 191, 202, 203, 204, 205, 206, 207, 208, 209, 210, 211, 212, 213}
    assert len(standing) == 31
    # 상시(PMDA 7건)와 2026년 이전 발표(MHRA 페이지 등) 모두 포함한다.
    assert sum(1 for item in standing if item['search_month'] == '상시') == 7
    assert sum(1 for item in standing if item.get('publisher', '').startswith('MHRA')) == 20


# ---------------------------------------------------------------- date cells

def test_ledger_cells_never_show_a_pre_2026_publish_date_or_the_word_standing():
    assert ledger_publish_date(dict(no=78, search_month='2026-07', publish_date='2013-08-16',
                                    change_date='2026-07-20')) == '-'
    assert ledger_publish_date(dict(no=207, search_month='상시')) == '-'
    assert ledger_publish_date(dict(no=206, search_month='2026-02', publish_date='')) == '-'
    assert ledger_publish_date(dict(no=1, search_month='2026-03', publish_date='2026-03-02')) == '2026-03-02'
    # 개정·업데이트일은 그대로 보여 준다.
    assert ledger_update_date(dict(no=78, change_date='2026-07-20')) == '2026-07-20'
    assert ledger_update_date(dict(no=68, revision_date='2026-08-03')) == '2026-08-03'
    assert ledger_update_date(dict(no=207, search_month='상시')) == '-'
    assert ledger_update_date(dict(no=1, change_date='2026-13-40')) == '-'


def test_report_column_uses_the_update_date_instead_of_a_pre_2026_publish_date():
    standing = dict(no=78, title='In vitro diagnostic point-of-care test devices',
                    publisher='MHRA (UK)', search_month='2026-07',
                    publish_date='2005-07-22', change_date='2026-07-14', summary='요약')
    html = monthly_report_html([standing], '전체', '전체')
    assert '2026-07-14' in html
    assert '2005-07-22' not in html
    assert '<td><span style="white-space:nowrap">2026-07-14</span></td>' in html


# ---------------------------------------------------------------- bottom placement

def test_whole_ledger_puts_standing_documents_below_every_2026_notice():
    ordered = sort_ledger_for_display(REAL)
    assert [item['no'] for item in ordered] != [item['no'] for item in REAL]
    flags = [is_standing_or_pre_2026(item) for item in ordered]
    assert flags == sorted(flags)  # False(2026 공고) 먼저, True(이전 발표·상시) 뒤
    assert len(ordered) == len(REAL)
    notices = [item for item in ordered if not is_standing_or_pre_2026(item)]
    assert [item['no'] for item in notices] == sorted(item['no'] for item in notices)


def test_bottom_rows_are_ordered_by_update_date_then_number():
    bottom = [item for item in sort_ledger_for_display(REAL) if is_standing_or_pre_2026(item)]
    dated = [ledger_update_date(item) for item in bottom if ledger_update_date(item) != '-']
    assert dated == sorted(dated, reverse=True)
    first_undated = next(index for index, item in enumerate(bottom) if ledger_update_date(item) == '-')
    assert all(ledger_update_date(item) == '-' for item in bottom[first_undated:])
    undated_numbers = [item['no'] for item in bottom[first_undated:]]
    assert undated_numbers == sorted(undated_numbers)


def test_general_tab_keeps_the_bottom_block():
    tab_items = filter_by_tab(REAL, VIEW_GENERAL)
    assert [item['no'] for item in tab_items] == [item['no'] for item in sort_ledger_for_display(REAL)]


# ---------------------------------------------------------------- rendered apps

APP_ITEMS = [
    dict(no=1, title='2026 MHRA notice', publisher='MHRA (UK)', search_month='2026-10',
         publish_date='2026-10-01', summary='새 공고 요약', url='https://example.org/new',
         view_tab='taewoong', doc_category='수평규격/QMS'),
    dict(no=2, title='2013 MHRA page', publisher='MHRA (UK)', search_month='2026-10',
         publish_date='2013-08-16', change_date='2026-10-16', summary='갱신된 기존 페이지',
         url='https://example.org/old', view_tab='taewoong', doc_category='수평규격/QMS'),
    dict(no=3, title='PMDA standing reference', publisher='PMDA (Japan)', search_month='상시',
         summary='상시 참고문서', url='https://example.org/pmda',
         view_tab='general', doc_category='대장/참고'),
    dict(no=4, title='FDA standing regulation', publisher='FDA (US)', search_month='2026-02',
         publish_date='', summary='발표일 없는 규정', url='https://example.org/fda',
         view_tab='general', doc_category='대장/참고'),
]


def _run_app(monkeypatch, filename):
    st.cache_data.clear()

    def request(self, method, url, **kwargs):
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(APP_ITEMS if url.endswith('regulations.json')
                                       else {'status': 'ok'}).encode()
        return response

    monkeypatch.setattr(requests.sessions.Session, 'request', request)
    app = AppTest.from_file(str(ROOT / filename), default_timeout=30).run()
    assert not app.exception
    return app


@pytest.mark.parametrize('filename', ['app.py', 'employee_app.py'])
def test_rendered_ledger_hides_pre_2026_dates_and_stands_the_rows_at_the_bottom(monkeypatch, filename):
    app = _run_app(monkeypatch, filename)
    assert '2026-10' in list(app.selectbox[0].options)
    assert '상시' not in list(app.selectbox[0].options)

    ledger = next(m.value for m in app.markdown
                  if '<table class="reg-table">' in m.value and 'PMDA standing reference' in m.value)
    rows = _rows(ledger)
    assert [row[0] for row in rows] == ['1', '2', '3', '4']
    assert rows[0][1] == '2026-10-01' and rows[0][2] == '-'
    # 2013년 발표 페이지: 고시일 없이 개정일만, 2026년 공고 다음(하단).
    assert rows[1][1] == '-' and rows[1][2] == '2026-10-16'
    assert rows[2][1] == '-' and rows[2][2] == '-'
    assert rows[3][1] == '-' and rows[3][2] == '-'
    assert '2013-08-16' not in ledger
    assert '상시' not in ledger
    assert '2026년 이전 발표·상시 문서 3건' in '\n'.join(c.value for c in app.caption)

    # 2026-10 조회: 2013년 발표 페이지는 사라진다.
    app.selectbox[0].select('2026-10').run()
    assert not app.exception
    ledger = next(m.value for m in app.markdown if '<table class="reg-table">' in m.value)
    assert [row[0] for row in _rows(ledger)] == ['1']
    report = next(m.value for m in app.markdown if 'class="monthly-report"' in m.value)
    assert report.count('<tr class="monthly-row">') == 1
    assert '2013 MHRA page' not in '\n'.join(m.value for m in app.markdown)
