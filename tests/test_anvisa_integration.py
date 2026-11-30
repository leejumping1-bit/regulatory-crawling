import json
from scripts.anvisa_collect import apply_row


def test_existing_row_preserves_independent_evidence_and_other_fields():
    existing = {'no': 301, 'publisher': 'ANVISA (Brazil)', 'doc_no': 'RDC 751/2022', 'revision_evidence': {'status': 'verified', 'before': 'original'}, 'other': 'retain', 'summary': 'old'}
    updated = {'publisher': 'ANVISA (Brazil)', 'doc_no': 'RDC 751/2022', 'summary': 'new'}
    result = apply_row([existing], updated)
    assert result[0]['revision_evidence'] == existing['revision_evidence']
    assert result[0]['other'] == 'retain'
    assert result[0]['summary'] == 'new'


def test_local_ledger_write_failure_keeps_watermark_for_retry(tmp_path, monkeypatch):
    import sys
    import pytest
    from collectors import anvisa
    from scripts import anvisa_collect as script
    directory = tmp_path / 'anvisa'
    ledger = tmp_path / 'regulations.json'
    ledger.write_text('[]')
    fetch = lambda: (b'%PDF-fixture', 'https://www.gov.br/anvisa/en/example.pdf')
    anvisa.collect(directory, fetch, lambda _: 'old')
    before = (directory / 'state.json').read_bytes()
    monkeypatch.setattr(script, 'DIRECTORY', directory)
    monkeypatch.setattr(script, 'LEDGER', ledger)
    monkeypatch.setattr(script, 'collect', lambda path: anvisa.collect(path, fetch, lambda _: 'new'))
    monkeypatch.setattr(sys, 'argv', ['anvisa_collect.py', '--local'])
    original = script.write_json
    def fail(path, value):
        if path == ledger:
            raise OSError('ledger failure')
        return original(path, value)
    monkeypatch.setattr(script, 'write_json', fail)
    with pytest.raises(OSError, match='ledger failure'):
        script.main()
    assert (directory / 'state.json').read_bytes() == before
    monkeypatch.setattr(script, 'write_json', original)
    script.main()
    assert json.loads((directory / 'status.json').read_text())['outcome'] == 'candidate'
