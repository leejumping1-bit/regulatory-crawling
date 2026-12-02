"""PMDA: 연도 없는 상시 참고 PDF와 개정판 선택."""
from collectors import pmda

LINKS = [
    ('Comparison table between ISO13485:2016 and MHLW MO169 Chapter 2, as revised in 2021',
     'https://www.pmda.go.jp/files/000239873.pdf'),
    ('Comparison table between ISO13485:2003 and MHLW MO169 Chapter 2, as revised in 2014',
     'https://www.pmda.go.jp/files/000239870.pdf'),
    ('Tentative translation of MHLW MO169 Chapter 3, as revised in 2021',
     'https://www.pmda.go.jp/files/000239874.pdf'),
    ('Tentative translation of MHLW MO169 Chapter 3, as revised in 2014',
     'https://www.pmda.go.jp/files/000239871.pdf'),
    ('Tentative translation of MHLW MO1 (Regulations for Enforcement of the Act)',
     'https://www.pmda.go.jp/files/000248606.pdf'),
    ('Standards for Re-manufactured Single-use Medical Devices',
     'https://www.pmda.go.jp/files/000248607.pdf'),
]


def test_latest_revision_is_selected_per_document_family():
    selected = pmda.select_documents(LINKS)
    urls = [url for _title, url, _year in selected]
    assert 'https://www.pmda.go.jp/files/000239873.pdf' in urls  # ISO 13485:2016 대비표(2021)
    assert 'https://www.pmda.go.jp/files/000239870.pdf' not in urls  # 2014년판
    assert 'https://www.pmda.go.jp/files/000239874.pdf' in urls
    assert 'https://www.pmda.go.jp/files/000239871.pdf' not in urls


def test_yearless_standing_documents_are_not_dropped():
    titles = [title for title, _url, _year in pmda.select_documents(LINKS)]
    assert 'Standards for Re-manufactured Single-use Medical Devices' in titles
    assert any('MO1' in title for title in titles)


def test_comparison_table_document_numbers_are_readable_and_distinct():
    first = pmda._doc_no(LINKS[0][0], LINKS[0][1])
    assert first == 'MHLW MO169 Ch.2 ISO 13485 대비표(2021)'
    assert pmda._doc_no(LINKS[2][0], LINKS[2][1]) == 'MHLW MO169 Ch.3 영문번역(2021)'
    assert pmda._doc_no(LINKS[5][0], LINKS[5][1]) == 'PMDA 재제조 일회용 의료기기 기준'


def test_undated_pdf_is_kept_as_an_evergreen_reference(monkeypatch):
    html = '<html><body>' + ''.join(
        f'<a href="{url.rsplit("pmda.go.jp", 1)[-1]}">{title}</a>' for title, url in LINKS) + '</body></html>'
    monkeypatch.setattr(pmda, 'fetch', lambda *a, **k: type('R', (), {
        'ok': True, 'robots_disallowed': False, 'text': html})())
    monkeypatch.setattr(pmda, '_pdf_text', lambda url: 'Extracted PDF text with requirements.')
    monkeypatch.setattr(pmda, 'build_item', lambda **kwargs: {'doc_no': kwargs['doc_no'], 'title': kwargs['title'],
                                                             'url': kwargs['url'], 'summary_status': 'source_extracted',
                                                             'summary': '요약'})
    items, block = pmda.run(2026, 1)
    assert block is None
    assert len(items) == 4  # Ch.2 대비표, Ch.3, MO1, 재제조 기준
    re_manufactured = [i for i in items if i['doc_no'] == 'PMDA 재제조 일회용 의료기기 기준'][0]
    assert re_manufactured['search_month'] == '상시'
    assert '상시 참고문서' in re_manufactured['date_note']


def test_today_only_mode_does_not_invent_a_publication(monkeypatch):
    monkeypatch.setattr(pmda, 'fetch', lambda *a, **k: type('R', (), {
        'ok': True, 'robots_disallowed': False, 'text': '<a href="/files/000248607.pdf">Standards for Re-manufactured Single-use Medical Devices</a>'})())
    items, block = pmda.run(2026, 1, today_only=True)
    assert items == [] and block is None
