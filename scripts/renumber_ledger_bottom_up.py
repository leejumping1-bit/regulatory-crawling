"""대장 번호를 '맨 밑이 1번' 체계로 한 번 정리한다.

기존 데이터는 최신 문서가 1번인 내림차순 번호였다. 사용자 요청에 따라 대장의
맨 아래 행이 1번이 되도록 현재 표시 순서(최신 공고 → 오래된 공고 → 2026년 이전
발표·상시 문서)의 역순으로 1..N을 부여한다.

이 정리는 한 번만 하면 된다. 이후에는 ``collectors.store.assign_document_numbers``
가 기존 번호를 그대로 두고 새 문서에만 ``max(no)+1`` 을 주므로 번호가 밀리지
않는다. 이미 새 체계인 파일에는 아무것도 하지 않는다(멱등).

    python scripts/renumber_ledger_bottom_up.py [--dry-run]
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app_logic import is_standing_or_pre_2026, ledger_update_date  # noqa: E402
from collectors.store import load_regulations, save_regulations  # noqa: E402


def _no(item):
    try:
        return int(item.get("no"))
    except (TypeError, ValueError):
        return 0


def current_display_order(items):
    """Return the ledger as it is shown today: notices (newest first) then standing.

    번호가 아직 내림차순(최신이 1번)인 상태를 전제로, 화면에 보이는 그대로의
    순서를 만든다.
    """
    notices = [item for item in items if not is_standing_or_pre_2026(item)]
    standing = [item for item in items if is_standing_or_pre_2026(item)]
    notices.sort(key=_no)
    standing.sort(key=lambda item: (ledger_update_date(item) != "-",
                                    ledger_update_date(item),
                                    -_no(item)),
                  reverse=True)
    return notices + standing


def renumber(items):
    """Assign 1..N bottom-up; return (items, ordered, changed)."""
    ordered = current_display_order(items)
    if len(ordered) < 2:
        return items, ordered, False
    if _no(ordered[0]) > _no(ordered[-1]):
        return items, ordered, False  # 이미 맨 밑이 1번인 체계
    total = len(ordered)
    for position, item in enumerate(ordered):
        item["no"] = total - position
    return items, ordered, True


def main():
    items = load_regulations()
    items, ordered, changed = renumber(items)
    if not changed:
        print("이미 '맨 밑 1번' 체계입니다. 변경 없음.")
        return
    print(f"번호 정리: {len(items)}건 · 맨 아래 1번 ~ 맨 위 {len(items)}번")
    if "--dry-run" in sys.argv[1:]:
        for item in ordered[:3] + ordered[-3:]:
            print(item["no"], item.get("publisher"), (item.get("title") or "")[:60])
        return
    save_regulations(items)
    print("저장 완료: data/regulations.json")


if __name__ == "__main__":
    main()
