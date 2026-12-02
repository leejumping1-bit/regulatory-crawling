"""MHRA: URL 단위 병합과 홍보·웹편집 잡음 제거."""
from collectors import mhra


def event(url, date, note, title='Medical devices guidance', doc_no='MHRA-page'):
    return {
        'publisher': 'MHRA (UK)', 'doc_no': doc_no, 'url': url, 'title': title,
        'change_date': date, 'publish_date': '2020-01-01', 'search_month': date[:7],
        'summary': '[MHRA 공식 변경 설명 (영문)]\n' + note, 'effective_date': None,
        'revision_evidence': {'status': 'revision_history', 'current_url': url,
                              'sections': [{'title': date, 'quote': note}]},
    }


def test_same_page_events_merge_into_one_row_with_the_latest_change():
    events = [
        event('https://www.gov.uk/guidance/example', '2026-02-03', 'Updated labelling.'),
        event('https://www.gov.uk/guidance/example', '2026-01-02', 'Updated registration.'),
        event('https://www.gov.uk/guidance/example', '2020-01-01', 'First published.'),
    ]
    merged = mhra.merge_events_by_page(events)
    assert len(merged) == 1
    row = merged[0]
    assert row['change_date'] == '2026-02-03'
    assert row['change_event_count'] == 3
    assert [h['date'] for h in row['change_history']] == ['2026-02-03', '2026-01-02', '2020-01-01']
    assert row['doc_no'].startswith('MHRA-')


def test_url_fragment_variants_are_the_same_page():
    events = [
        event('https://www.gov.uk/guidance/example#full-publication-update-history', '2026-02-03', 'Updated labelling.'),
        event('https://www.gov.uk/guidance/example', '2026-01-02', 'Updated registration.'),
    ]
    merged = mhra.merge_events_by_page(events)
    assert len(merged) == 1
    assert merged[0]['url'] == 'https://www.gov.uk/guidance/example'


def test_trivial_web_edit_notes_are_dropped_from_the_history():
    events = [
        event('https://www.gov.uk/guidance/example', '2026-03-01', 'Removed a link to the closed survey.'),
        event('https://www.gov.uk/guidance/example', '2026-02-01', 'Updated the contact email address.'),
        event('https://www.gov.uk/guidance/example', '2026-01-01', 'Added a new registration requirement for manufacturers.'),
    ]
    merged = mhra.merge_events_by_page(events)
    row = merged[0]
    assert row['change_date'] == '2026-01-01'
    assert [h['note'] for h in row['change_history']] == ['Added a new registration requirement for manufacturers.']
    # 웹편집 잡음은 이력에도, 메타데이터에도 남기지 않는다.
    assert 'trivial_edit_history' not in row


def test_page_order_and_link_edits_are_trivial():
    assert mhra.is_trivial_edit('Reordered the page and updated the table of contents.')
    assert mhra.is_trivial_edit('웹페이지 순서를 재배치하고 제목과 목차를 수정했다.')
    assert mhra.is_trivial_edit('작동하지 않는 링크를 수정했다.')
    assert not mhra.is_trivial_edit('Added a new fee and extended the registration deadline.')
    assert not mhra.is_trivial_edit('알코올만 함유한 스와브는 의료기기로 간주된다는 문구로 변경했다.')


def test_promotional_news_pages_are_not_returned():
    events = [
        event('https://www.gov.uk/government/news/beat-the-heat-mhra-urges-people-to-take-extra-care',
              '2026-07-29', 'First published.', title='Beat the heat: MHRA urges people to take extra care with medical devices this summer'),
        event('https://www.gov.uk/government/news/mhra-hires-top-global-tech-talent',
              '2026-04-29', 'First published.', title='MHRA hires top global tech talent to transform regulation of medicines and medical devices'),
        event('https://www.gov.uk/guidance/example', '2026-02-03', 'Updated labelling.'),
    ]
    merged = mhra.merge_events_by_page(events)
    assert [row['url'] for row in merged] == ['https://www.gov.uk/guidance/example']


def test_regulatory_news_is_not_treated_as_promotional():
    assert not mhra.is_promotional_news(
        'https://www.gov.uk/government/news/government-confirms-indefinite-recognition-of-ce-marked-medical-devices',
        'Government confirms indefinite recognition of CE marked medical devices')
    assert not mhra.is_promotional_news(
        'https://www.gov.uk/government/news/uk-and-us-deepen-regulatory-cooperation-on-medical-devices',
        'UK and US deepen regulatory cooperation on medical devices')
