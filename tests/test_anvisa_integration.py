from scripts.anvisa_collect import apply_row


def test_existing_row_preserves_independent_evidence_and_other_fields():
    existing = {'no': 301, 'publisher': 'ANVISA (Brazil)', 'doc_no': 'RDC 751/2022', 'revision_evidence': {'status': 'verified', 'before': 'original'}, 'other': 'retain', 'summary': 'old'}
    updated = {'publisher': 'ANVISA (Brazil)', 'doc_no': 'RDC 751/2022', 'summary': 'new'}
    result = apply_row([existing], updated)
    assert result[0]['revision_evidence'] == existing['revision_evidence']
    assert result[0]['other'] == 'retain'
    assert result[0]['summary'] == 'new'
