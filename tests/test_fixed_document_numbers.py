"""고정 번호 체계: 대장 맨 아래가 1번, 새 문서만 max+1, 기존 번호는 불변.

사용자 규칙: "내림차순으로 하면 자꾸 새로부여해야되니 오름차순(맨 밑에가 1번)으로
하고 새로업데이트되면 그냥 숫자늘려가게"
"""
import json
from pathlib import Path

from app_logic import filter_by_tab, sort_ledger_for_display
from collectors import store
from collectors.applicability import VIEW_GENERAL, VIEW_TAEWOONG
from collectors.store import assign_document_numbers, upsert_regulations

ROOT = Path(__file__).resolve().parents[1]
REAL = json.loads((ROOT / 'data' / 'regulations.json').read_text(encoding='utf-8'))


def _numbers(items):
    return {item['doc_no']: item['no'] for item in items}


def _seed(tmp_path, monkeypatch, items):
    monkeypatch.setattr(store, 'DATA_PATH', str(tmp_path / 'regulations.json'))
    store.save_regulations(items)
    return store.load_regulations()


# ---------------------------------------------------------------- 새 번호 부여

def test_new_document_takes_max_plus_one_and_keeps_existing_numbers(tmp_path, monkeypatch):
    stored = _seed(tmp_path, monkeypatch, [
        {'publisher': 'FDA (US)', 'doc_no': 'A', 'title': 'oldest', 'publish_date': '2026-01-05'},
        {'publisher': 'FDA (US)', 'doc_no': 'B', 'title': 'newest', 'publish_date': '2026-03-01'},
    ])
    before = _numbers(stored)
    assert sorted(before.values()) == [1, 2]

    stored = upsert_regulations([
        {'publisher': 'FDA (US)', 'doc_no': 'C', 'title': 'brand new', 'publish_date': '2026-04-02'},
    ])
    after = _numbers(stored)
    assert after['C'] == max(x['no'] for x in stored) == 3
    # 기존 번호는 새 문서가 들어와도 그대로다.
    assert after['A'] == before['A'] and after['B'] == before['B']


def test_batch_of_new_documents_is_numbered_oldest_first(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch, [
        {'publisher': 'FDA (US)', 'doc_no': 'A', 'title': 'existing', 'publish_date': '2026-01-05'},
    ])
    stored = upsert_regulations([
        {'publisher': 'FDA (US)', 'doc_no': 'C', 'title': 'later', 'change_date': '2026-05-02'},
        {'publisher': 'FDA (US)', 'doc_no': 'B', 'title': 'earlier', 'publish_date': '2026-04-01'},
    ])
    # 여러 건이 한 번에 들어오면 오래된 순으로 +1, 최신 문서가 가장 큰 번호.
    assert _numbers(stored) == {'A': 1, 'B': 2, 'C': 3}


def test_recrawl_of_known_documents_keeps_every_number(tmp_path, monkeypatch):
    rows = [
        {'publisher': 'FDA (US)', 'doc_no': 'A', 'title': 'oldest', 'publish_date': '2026-01-05'},
        {'publisher': 'MHRA (UK)', 'doc_no': 'B', 'title': 'newest', 'publish_date': '2026-03-01'},
    ]
    before = _numbers(_seed(tmp_path, monkeypatch, rows))
    again = upsert_regulations([dict(row, summary='다시 받은 요약') for row in rows])
    assert _numbers(again) == before
    # 대장 맨 아래(가장 오래된 문서)가 1번, 최신이 가장 큰 번호.
    assert before == {'A': 1, 'B': 2}


def test_recrawl_does_not_renumber_a_late_added_older_document(tmp_path, monkeypatch):
    """번호는 날짜순이 아니라 들어온 순서를 기억해야 한다."""
    rows = [
        {'publisher': 'FDA (US)', 'doc_no': 'A', 'title': '2026-01', 'publish_date': '2026-01-05'},
        {'publisher': 'FDA (US)', 'doc_no': 'B', 'title': '2026-03', 'publish_date': '2026-03-01'},
    ]
    _seed(tmp_path, monkeypatch, rows)
    # 뒤늦게 발견된 오래된 문서: 날짜는 가장 이르지만 번호는 마지막에 받는다.
    stored = upsert_regulations([
        {'publisher': 'FDA (US)', 'doc_no': 'D', 'title': '2025-06', 'publish_date': '2025-06-01'},
    ])
    assert _numbers(stored) == {'A': 1, 'B': 2, 'D': 3}

    # 다음 날 전체 재수집: 모든 문서가 번호 없이 다시 들어와도 기존 번호를 유지한다.
    stored = upsert_regulations([
        {'publisher': 'FDA (US)', 'doc_no': 'D', 'title': '2025-06', 'publish_date': '2025-06-01', 'summary': '갱신'},
        {'publisher': 'FDA (US)', 'doc_no': 'B', 'title': '2026-03', 'publish_date': '2026-03-01', 'summary': '갱신'},
        {'publisher': 'FDA (US)', 'doc_no': 'A', 'title': '2026-01', 'publish_date': '2026-01-05', 'summary': '갱신'},
    ])
    assert _numbers(stored) == {'A': 1, 'B': 2, 'D': 3}


def test_document_without_a_number_gets_the_next_one_last():
    items = [
        {'no': 7, 'doc_no': 'kept', 'publish_date': '2026-01-01'},
        {'doc_no': 'first new', 'publish_date': '2026-02-01'},
        {'doc_no': 'undated new'},
        {'doc_no': 'later new', 'publish_date': '2026-01-15'},
    ]
    numbers = _numbers(assign_document_numbers(items))
    assert numbers['kept'] == 7
    assert numbers['later new'] == 8
    assert numbers['first new'] == 9
    assert numbers['undated new'] == 10  # 날짜 없는 문서는 뒤에서 가장 큰 번호


def test_duplicate_numbers_keep_the_first_row_and_renumber_the_rest():
    items = [
        {'no': 3, 'doc_no': 'first'},
        {'no': 3, 'doc_no': 'duplicate'},
        {'no': 1, 'doc_no': 'bottom'},
    ]
    assert _numbers(assign_document_numbers(items)) == {
        'first': 3, 'duplicate': 4, 'bottom': 1,
    }


# ---------------------------------------------------------------- 실제 데이터

def test_real_ledger_numbers_are_unique_and_contiguous_from_one():
    numbers = [item['no'] for item in REAL]
    assert all(isinstance(value, int) for value in numbers)
    assert sorted(numbers) == list(range(1, len(REAL) + 1))


def test_real_ledger_display_reads_bottom_up_from_one():
    ordered = sort_ledger_for_display(REAL)
    numbers = [item['no'] for item in ordered]
    assert len(numbers) == len(REAL)
    # 맨 위가 가장 큰 번호(최신), 맨 아래가 1번.
    assert numbers == sorted(numbers, reverse=True)
    assert numbers[0] == len(REAL) and numbers[-1] == 1


def test_both_tabs_use_the_same_canonical_number():
    general = {item['doc_no']: item['no'] for item in filter_by_tab(REAL, VIEW_GENERAL)}
    taewoong = filter_by_tab(REAL, VIEW_TAEWOONG)
    assert taewoong
    for item in taewoong:
        assert general[item['doc_no']] == item['no']  # 탭마다 다시 매기지 않는다
    assert [item['no'] for item in taewoong] == sorted((item['no'] for item in taewoong),
                                                       reverse=True)
