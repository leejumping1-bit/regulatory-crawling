"""월별 보고서 날짜 열: 2026+ 공고는 고시일(또는 MHRA 업데이트일), 그 이전 발표·상시는 개정일."""
from html.parser import HTMLParser

import pytest

from app_logic import filter_by_month, filter_by_publisher, monthly_report_html


class Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == 'tr' and dict(attrs).get('class') == 'monthly-row':
            self.row = []
        elif tag == 'td' and self.row is not None:
            self.cell = ''

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data

    def handle_endtag(self, tag):
        if tag == 'td' and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == 'tr' and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def dates(items, month='전체', publisher='전체'):
    selected = filter_by_publisher(filter_by_month(items, month), publisher)
    html = monthly_report_html(selected, month, publisher)
    parser = Rows()
    parser.feed(html)
    return {row[0]: row[1] for row in parser.rows}, html


def test_mhra_notice_published_in_2026_follows_its_row_month_in_overall_view():
    items = [dict(no=1, publisher='MHRA (UK)', search_month='2026-10',
                  publish_date='2026-10-01', change_date='2026-10-16')]
    result, html = dates(items)
    assert result['1'] == '2026-10-16'
    assert '<th>고시일</th>' in html


def test_mhra_page_first_published_before_2026_shows_only_its_update_date():
    item = dict(no=1, publisher='MHRA (UK)', search_month='2026-10',
                publish_date='2020-02-11', change_date='2026-10-16')
    result, _html = dates([item])
    assert result['1'] == '2026-10-16'
    # 2020년 발표 문서는 월 조회에 잡히지 않고 전체에서만 보인다.
    assert dates([item], '2026-10')[0] == {}


@pytest.mark.parametrize('fields, expected', [
    (dict(publish_date='2026-10-01', change_date='2026-10-16', revision_date='2026-10-20'), '2026-10-16'),
    (dict(publish_date='2026-10-01', change_date='2026-09-16', revision_date='2026-10-20'), '2026-10-20'),
    (dict(publish_date='2026-10-01', change_date='2026-09-16'), '2026-10-01'),
    (dict(publish_date='2026-10', change_date='2026-09-16'), '2026-10'),
    (dict(publish_date='2026-10-01', change_date='2026-10'), '2026-10'),
])
def test_mhra_date_priority_and_precision(fields, expected):
    item = dict(no=1, publisher='MHRA (UK)', search_month='2026-10', **fields)
    assert dates([item])[0]['1'] == expected


@pytest.mark.parametrize('fields, expected', [
    (dict(publish_date='2020-02-11', change_date='2026-10-16'), '2026-10-16'),
    (dict(publish_date='2020-02-11', change_date='2026-09'), '2026-09'),
    (dict(publish_date='2020-02-11', change_date='2026-10-99'), '-'),
    (dict(publish_date='2020-02-11'), '-'),
    (dict(publish_date='2025-12-17', revision_date='2026-01-20'), '2026-01-20'),
    (dict(search_month='상시'), '-'),
])
def test_pre_2026_and_standing_documents_show_only_a_real_update_date(fields, expected):
    item = dict(no=1, publisher='MHRA (UK)', **{'search_month': '2026-10', **fields})
    assert dates([item])[0]['1'] == expected


def test_unknown_month_and_escaping():
    items = [
        dict(no=1, publisher='MHRA (UK)', search_month='2026-10', publish_date='2026-10-01', change_date='2026-10-09'),
        dict(no=2, publisher='MHRA (UK)', search_month='2026-11', publish_date='2020-01-01', revision_date='2026-11-02'),
        dict(no=3, publisher='MHRA (UK)', search_month='UNKNOWN', publish_date='<img src=x>', change_date='2026-10-09'),
        dict(no=4, publisher='FDA (US)', search_month='2026-10', publish_date='2026-10-02', change_date='2026-10-09'),
        dict(no=5, publisher='FDA (US)', search_month='2026-10', title='<b>Title</b>', publish_date='2026-10-02'),
    ]
    result, html = dates(items)
    # 2020년 발표(2)와 날짜를 파싱할 수 없는 문서(3)는 전체에서만 개정일로 보인다.
    assert result == {'1': '2026-10-09', '2': '2026-11-02', '3': '2026-10-09',
                      '4': '2026-10-02', '5': '2026-10-02'}
    assert '&lt;b&gt;Title&lt;/b&gt;' in html and '<b>Title</b>' not in html
    assert '2020-01-01' not in html and '<img src=x>' not in html
    # 특정 월 조회에는 2026년 이후 발표분만 남는다.
    assert dates(items, '2026-10', 'MHRA (UK)')[0] == {'1': '2026-10-09'}
    assert dates(items, '2026-10', 'FDA (US)')[0] == {'4': '2026-10-02', '5': '2026-10-02'}
