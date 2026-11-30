import json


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
