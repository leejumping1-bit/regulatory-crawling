"""TGA: 직접 조회 타임아웃 시 r.jina.ai 대체 경로와 날짜 파싱."""
import pytest

from collectors import pipeline, tga


@pytest.fixture(autouse=True)
def _no_repository_snapshot_writes(monkeypatch):
    """수집 테스트가 실제 data/snapshots 파일을 덮어쓰지 않게 한다."""
    monkeypatch.setattr(pipeline, 'save_snapshot', lambda *args, **kwargs: None)

JINA_MARKDOWN = """Title: Australian Regulatory Guidelines for Medical Devices (ARGMD)

URL Source: https://www.tga.gov.au/products/medical-devices/overview/australian-regulatory-guidelines-medical-devices-argmd

Published Time: 2025-04-07T16:47:07+10:00

Markdown Content:
[Skip to main content](https://www.tga.gov.au/#main-content)
![Image 3: TGA](https://www.tga.gov.au/logo.png)

# Australian Regulatory Guidelines for Medical Devices (ARGMD)

The Australian Regulatory Guidelines for Medical Devices (ARGMD) is an index of Guidance.

Last updated

9 December 2024

*    Listen
*    Print
*    Share

On this page:

The Australian Regulatory Guidelines for Medical Devices (ARGMD) is an index of Guidance relating to medical devices in Australia. This includes the Essential Principles, conformity assessment, classification and post market requirements.

## Medical device inclusion

Medical devices must be included in the ARTG before supply.

Related content

Was this page helpful?
"""


def test_last_updated_and_published_dates_are_parsed():
    assert tga.parse_last_updated(JINA_MARKDOWN) == '2024-12-09'
    assert tga.parse_published(JINA_MARKDOWN) == '2025-04-07'


def test_markdown_body_keeps_the_page_content_and_drops_navigation():
    body = tga._markdown_body(JINA_MARKDOWN)
    assert 'Essential Principles' in body
    assert 'Medical devices must be included in the ARTG' in body
    assert 'https://www.tga.gov.au' not in body
    assert 'Listen' not in body
    assert 'Related content' not in body


def test_tga_uses_the_reader_fallback_when_the_site_times_out(monkeypatch):
    monkeypatch.setattr(tga, '_direct_fetch', lambda *a, **k: (None, 'ReadTimeout: timed out'))
    monkeypatch.setattr(tga, '_jina_fetch', lambda *a, **k: JINA_MARKDOWN)
    items, block = tga.run()
    assert block is None
    assert len(items) == 1
    item = items[0]
    assert item['collection_route'] == 'jina'
    assert item['change_date'] == '2024-12-09'
    assert item['publish_date'] == '2025-04-07'
    assert item['doc_no'] == 'ARGMD'
    assert item['summary_status'] == 'source_extracted'


def test_both_routes_failing_is_reported_not_silently_empty(monkeypatch):
    monkeypatch.setattr(tga, '_direct_fetch', lambda *a, **k: (None, 'ReadTimeout'))
    monkeypatch.setattr(tga, '_jina_fetch', lambda *a, **k: None)
    items, block = tga.run()
    assert items == []
    assert block is not None and block.ok is False
    assert 'TGA' in (block.error or '')
