import json


def test_known_duplicate_links_compare_and_keep_canonical(monkeypatch):
    from collectors import anvisa
    html = f'<a href="{anvisa.FALLBACK}">RDC 751</a><a href="{anvisa.ALTERNATE}">RDC 751</a>'
    def get(url):
        if url == anvisa.LANDING:
            return html.encode(), url
        return b'%PDF-same', url
    monkeypatch.setattr(anvisa, 'get', get)
    monkeypatch.setattr(anvisa, 'extract_pdf', lambda b: 'verified English text')
    assert anvisa.fetch_pdf() == (b'%PDF-same', anvisa.FALLBACK)
    def changed(url):
        if url == anvisa.LANDING:
            return html.encode(), url
        return (b'%PDF-changed' if url == anvisa.ALTERNATE else b'%PDF-same'), url
    monkeypatch.setattr(anvisa, 'get', changed)
    import pytest
    with pytest.raises(RuntimeError, match='conflict'):
        anvisa.fetch_pdf()


def test_changed_reference_uses_detection_month_and_retains_it_on_repeat(tmp_path):
    from collectors.anvisa import collect
    from app_logic import monthly_report_date
    fetch = lambda: (b'%PDF-fixture', 'https://www.gov.br/anvisa/en/example.pdf')
    collect(tmp_path, fetch, lambda _: 'original')
    changed = collect(tmp_path, fetch, lambda _: 'changed')['row']
    repeated = collect(tmp_path, fetch, lambda _: 'changed')['row']
    detected = changed['anvisa_comparison']['detected_at'][:10]
    assert changed['search_month'] == detected[:7] == repeated['search_month']
    assert monthly_report_date(changed) == (detected, ' (감지일)')
    assert changed['publish_date'] == ''
    assert changed['original_issue_date'] == '2022-09-15'


def test_pdf_byte_only_change_is_separate_from_text_change(tmp_path):
    from collectors.anvisa import collect
    url = 'https://www.gov.br/anvisa/en/example.pdf'
    collect(tmp_path, lambda: (b'%PDF-first', url), lambda _: 'same text')
    result = collect(tmp_path, lambda: (b'%PDF-second', url), lambda _: 'same text')
    assert result['status'] == 'unchanged'
    assert result['status_data']['pdf_bytes_changed'] is True
    assert result['row']['anvisa_comparison'] is None


def test_baseline_unchanged_changed_and_error_preserve_evidence(tmp_path):
    from collectors.anvisa import collect
    texts = iter(['RDC 751 Article 1. Original text.', 'RDC 751  Article 1. Original text.', 'RDC 751 Article 1. Changed text.'])
    def fetch():
        return b'%PDF-fixture', 'https://www.gov.br/anvisa/en/example.pdf'
    def extract(_):
        return next(texts)
    a = collect(tmp_path, fetch, extract)
    assert a['status'] == 'baseline'
    assert a['row']['effective_date'] == '2023-03-01'
    b = collect(tmp_path, fetch, extract)
    assert b['status'] == 'unchanged'
    c = collect(tmp_path, fetch, extract)
    assert c['status'] == 'candidate'
    assert 'Original text' in c['row']['anvisa_comparison']['before']
    assert 'Changed text' in c['row']['anvisa_comparison']['after']
    state = json.loads((tmp_path / 'state.json').read_text())
    def fail():
        raise RuntimeError('offline')
    d = collect(tmp_path, fail, extract)
    assert d['status'] == 'error'
    assert json.loads((tmp_path / 'state.json').read_text()) == state
    assert (tmp_path / 'versions' / (state['current'] + '.json')).exists()
    assert (tmp_path / 'versions' / (state['previous'] + '.json')).exists()


def test_ui_staleness_and_candidate_labels():
    from app_logic import anvisa_status_messages
    from datetime import datetime, timezone
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    assert any('수동 확인 권장' in x for x in anvisa_status_messages(None, now))
    assert not any('수동 확인 권장' in x for x in anvisa_status_messages({'status':'ok', 'checked_at':now.isoformat()}, now))
    assert any('법령 개정' in x for x in anvisa_status_messages(None, now))


def test_official_rejects_encoded_path_escape_and_credentials():
    from collectors.anvisa import official
    assert not official("https://www.gov.br/anvisa/en/%2e%2e/pt-br/secret.pdf")
    assert not official("https://user@www.gov.br/anvisa/en/file.pdf")


def test_invalid_baseline_hash_is_rejected_without_reading_outside(tmp_path):
    from collectors.anvisa import collect
    (tmp_path / "state.json").write_text(json.dumps({"current": "../../outside"}))
    result = collect(tmp_path, lambda: (_ for _ in ()).throw(AssertionError("must not fetch")))
    assert result["status"] == "error"
    assert "invalid baseline" in result["status_data"]["error"]


def test_non_english_pdf_is_rejected(monkeypatch):
    from collectors import anvisa
    class Page:
        def extract_text(self): return "RDC No. 751 " + "português " * 200
    class Reader:
        pages = [Page()]
        def __init__(self, *args, **kwargs): pass
    monkeypatch.setattr(anvisa, "PdfReader", Reader)
    import pytest
    with pytest.raises(ValueError): anvisa.extract_pdf(b"%PDF-")


def test_scheduled_workflow_suppresses_python_bytecode():
    from pathlib import Path
    workflow = (Path(__file__).parents[1] / ".github/workflows/anvisa.yml").read_text()
    assert "PYTHONDONTWRITEBYTECODE: '1'" in workflow


def test_last_comparison_is_not_presented_as_fresh_after_error():
    from app_logic import anvisa_status_messages
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    assert any('수동 확인 권장' in x for x in anvisa_status_messages({'status': 'error', 'checked_at': now.isoformat()}, now))


def test_status_write_failure_does_not_advance_watermark_and_retry_reports_candidate(tmp_path, monkeypatch):
    from collectors import anvisa
    fetch = lambda: (b'%PDF-fixture', 'https://www.gov.br/anvisa/en/example.pdf')
    assert anvisa.collect(tmp_path, fetch, lambda _: 'old')['status'] == 'baseline'
    before = (tmp_path / 'state.json').read_bytes()
    write = anvisa.write_json
    def fail_status(path, value):
        if path.name == 'status.json':
            raise OSError('injected status failure')
        return write(path, value)
    monkeypatch.setattr(anvisa, 'write_json', fail_status)
    import pytest
    with pytest.raises(OSError, match='injected'):
        anvisa.collect(tmp_path, fetch, lambda _: 'new')
    assert (tmp_path / 'state.json').read_bytes() == before
    monkeypatch.setattr(anvisa, 'write_json', write)
    assert anvisa.collect(tmp_path, fetch, lambda _: 'new')['status'] == 'candidate'


def test_discovery_changed_named_link_requires_review(monkeypatch):
    from collectors import anvisa
    new = 'https://www.gov.br/anvisa/en/rules-and-regulations/arquivos/new-reference.pdf'
    def get(url):
        if url == anvisa.LANDING:
            return f'<a href="{new}">RDC 751/2022 English</a>'.encode(), url
        if url == new:
            return b'%PDF-new', url
        if url == anvisa.FALLBACK:
            return b'%PDF-old', url
        raise OSError(url)
    monkeypatch.setattr(anvisa, 'get', get)
    monkeypatch.setattr(anvisa, 'extract_pdf', lambda data: 'verified')
    import pytest
    with pytest.raises(RuntimeError, match='canonical link missing'):
        anvisa.fetch_pdf()


def test_discovery_unavailable_or_ambiguous_is_error_even_if_old_exists(monkeypatch):
    from collectors import anvisa
    import pytest
    def get(url):
        if url == anvisa.LANDING:
            raise OSError('landing unavailable')
        return b'%PDF-old', url
    monkeypatch.setattr(anvisa, 'get', get)
    monkeypatch.setattr(anvisa, 'extract_pdf', lambda data: 'verified')
    with pytest.raises(RuntimeError, match='discovery'):
        anvisa.fetch_pdf()


def test_discovery_checks_linked_archive_and_rejects_ambiguous_versions(monkeypatch):
    from collectors import anvisa
    import pytest
    archive = 'https://www.gov.br/anvisa/en/archive'
    first = 'https://www.gov.br/anvisa/en/rdc-751-old.pdf'
    second = 'https://www.gov.br/anvisa/en/renamed.pdf'
    def get(url):
        if url == anvisa.LANDING:
            return f'<a href="{first}">RDC 751</a><a href="{archive}">Archives</a>'.encode(), url
        if url == archive:
            return f'<a href="{second}">RDC 751/2022 English</a>'.encode(), url
        raise AssertionError('ambiguous documents must not be selected')
    monkeypatch.setattr(anvisa, 'get', get)
    with pytest.raises(RuntimeError, match='found 2'):
        anvisa.fetch_pdf()


def test_discovery_flags_english_pdf_linked_on_portuguese_site(monkeypatch):
    from collectors import anvisa
    import pytest
    html = '''<a href="/anvisa/en/rdc-751.pdf">RDC 751</a>
              <a href="/anvisa/pt-br/arquivos/rdc-751-2022-en.pdf">RDC 751/2022</a>'''
    monkeypatch.setattr(anvisa, 'get', lambda url: (html.encode(), url))
    with pytest.raises(RuntimeError, match='found 2'):
        anvisa.fetch_pdf()


def test_comparison_records_excerpt_and_omissions(tmp_path):
    from collectors.anvisa import collect
    fetch = lambda: (b"%PDF-fixture", "https://www.gov.br/anvisa/en/example.pdf")
    old = " ".join(f"anchor{i} " * 15 + f"old{i}" for i in range(7))
    new = " ".join(f"anchor{i} " * 15 + f"new{i}" for i in range(7))
    collect(tmp_path, fetch, lambda _: old)
    c = collect(tmp_path, fetch, lambda _: new)["row"]["anvisa_comparison"]
    assert c["excerpt"] is True and c["omitted_changes"] == 2
    assert json.loads((tmp_path / "state.json").read_text())["comparison"] == c

def test_comparison_marks_character_truncation(tmp_path):
    from collectors.anvisa import collect
    fetch = lambda: (b"%PDF-fixture", "https://www.gov.br/anvisa/en/example.pdf")
    collect(tmp_path, fetch, lambda _: "A" * 2000)
    c = collect(tmp_path, fetch, lambda _: "B" * 2000)["row"]["anvisa_comparison"]
    assert c["snippets"][0]["before_truncated"] and c["snippets"][0]["after_truncated"]

def test_pt_candidate_discovery_handles_download_suffix(monkeypatch):
    from collectors import anvisa
    import pytest
    pt = "https://www.gov.br/anvisa/pt-br/arquivos/rdc-751-2022-en.pdf/@@download/file"
    html = f'<a href="{anvisa.FALLBACK}">RDC 751</a><a href="{pt}">RDC 751</a>'
    monkeypatch.setattr(anvisa, "get", lambda url: (html.encode(), url))
    with pytest.raises(RuntimeError, match="found 2"):
        anvisa.fetch_pdf()
