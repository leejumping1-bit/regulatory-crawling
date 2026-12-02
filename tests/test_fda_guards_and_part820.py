"""FDA: 비의료기기 문서 제외와 Part 820 복구 가드."""
import json
from types import SimpleNamespace

import pytest

from collectors import fda


@pytest.fixture(autouse=True)
def _no_snapshot_writes(monkeypatch):
    monkeypatch.setattr(fda, 'save_snapshot', lambda *a, **k: None)


def document(**overrides):
    value = {'document_number': '2026-12345', 'title': 'Color Additive Petition From the International Association',
             'type': 'Rule', 'action': 'Final rule.', 'publication_date': '2026-04-01',
             'effective_on': None, 'html_url': 'https://www.federalregister.gov/documents/2026/04/01/2026-12345/example',
             'abstract': 'A colour additive rule.', 'raw_text_url': 'https://www.federalregister.gov/documents/full_text/text/2026/04/01/2026-12345.txt',
             'agencies': [{'slug': 'food-and-drug-administration'}]}
    value.update(overrides)
    return value


def response(rows):
    return SimpleNamespace(ok=True, text=json.dumps({'count': len(rows), 'total_pages': 1, 'results': rows}))


@pytest.mark.parametrize('title', [
    'Color Additive Petition From the International Association of Color Manufacturers; Request To Amend',
    'Revocation of the Color Additive Listing for Use of Orange B on Casings or Surfaces of Frankfurters',
    'Drug Establishment Registration and Drug Listing Requirements for Establishments',
    'Listing of Color Additives Exempt From Certification; Spirulina Extract',
])
def test_off_target_document_families_are_skipped_without_fetching(monkeypatch, title):
    monkeypatch.setattr(fda, 'federal_register_fetch', lambda url: response([document(title=title)]))
    monkeypatch.setattr(fda, 'fetch_fr_text', lambda url: pytest.fail('off-target document must not be fetched'))
    assert fda.discover_federal_register(2026, 1) == []


def test_off_target_family_wins_even_when_the_body_mentions_devices_twice(monkeypatch):
    monkeypatch.setattr(fda, 'federal_register_fetch',
                        lambda url: response([document(title='Color Additive Petition From Environmental Defense Fund')]))
    monkeypatch.setattr(fda, 'fetch_fr_text',
                        lambda url: 'A medical device is not a colour additive. Medical devices are regulated elsewhere.')
    assert fda.discover_federal_register(2026, 1) == []


# --- 21 CFR Part 820 ---------------------------------------------------------

def test_part_820_is_restored_when_the_ledger_has_no_row(monkeypatch, tmp_path):
    monkeypatch.setattr(fda, 'load_previous_snapshot', lambda *a: '2026-02-04')  # snapshot says up to date
    monkeypatch.setattr(fda, 'load_regulations', lambda: [])
    monkeypatch.setattr(fda, '_get_latest_issue_date', lambda: ('2026-02-04', None))
    monkeypatch.setattr(fda, 'fetch', lambda url, **kwargs: SimpleNamespace(ok=True, text=_part_xml('text' if url.endswith('2026-02-04') else 'prior')))
    monkeypatch.setattr(fda, 'summarize', lambda title, body: '요약')
    monkeypatch.setattr(fda, 'guess_manufacturer_obligation', lambda title, body: True)

    items, error = fda._run_part_820(2026, 1)

    assert error is None
    assert [item['doc_no'] for item in items] == ['21 CFR Part 820']
    assert items[0]['manufacturer_obligation'] == '★'
    assert items[0]['summary'] == '요약'


def test_part_820_is_skipped_when_already_stored_and_current(monkeypatch):
    monkeypatch.setattr(fda, 'load_previous_snapshot', lambda *a: '2026-02-04')
    monkeypatch.setattr(fda, 'load_regulations',
                        lambda: [{'publisher': 'FDA (US)', 'doc_no': '21 CFR Part 820'}])
    monkeypatch.setattr(fda, '_get_latest_issue_date', lambda: ('2026-02-04', None))
    monkeypatch.setattr(fda, 'fetch', lambda *a, **k: pytest.fail('no fetch expected'))
    assert fda._run_part_820(2026, 1) == ([], None)


def test_part_820_is_restored_even_when_the_amendment_predates_the_window(monkeypatch):
    monkeypatch.setattr(fda, 'load_previous_snapshot', lambda *a: None)
    monkeypatch.setattr(fda, 'load_regulations', lambda: [])
    monkeypatch.setattr(fda, '_get_latest_issue_date', lambda: ('2024-02-02', None))
    monkeypatch.setattr(fda, 'fetch', lambda url, **kwargs: SimpleNamespace(ok=True, text=_part_xml('text' if url.endswith('2024-02-02') else 'prior')))
    monkeypatch.setattr(fda, 'summarize', lambda title, body: '요약')
    monkeypatch.setattr(fda, 'guess_manufacturer_obligation', lambda title, body: False)

    items, error = fda._run_part_820(2026, 1)
    assert error is None
    assert [item['doc_no'] for item in items] == ['21 CFR Part 820']


def _part_xml(text):
    return f'<DIV5 TYPE="PART" N="820"><HEAD>PART 820</HEAD><P>{text}</P></DIV5>'
