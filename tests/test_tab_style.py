from pathlib import Path
import re

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("name", ["app.py", "employee_app.py"])
def test_tabs_have_distinct_accessible_button_styles(name):
    text = (ROOT / name).read_text(encoding="utf-8")
    assert re.search(r'\.stTabs\s+\[role="tab"\]\s*\{[^}]*border-radius\s*:\s*[^;]+;', text)
    assert re.search(r'\.stTabs\s+\[role="tab"\]\[aria-selected="true"\]\s*\{[^}]*background\s*:\s*#1d4ed8;[^}]*color\s*:\s*#fff;', text)
    assert '.stTabs [role="tab"]:focus-visible' in text
    assert '.stTabs [data-baseweb="tab-highlight"]' in text
    assert '.stTabs [data-baseweb="tab-border"]' in text


@pytest.mark.parametrize("name", ["app.py", "employee_app.py"])
def test_selected_tab_has_no_sky_blue_bottom_bar(name):
    """선택 탭 아래에 붙던 하늘색 포인트 선(inset box-shadow / border-bottom)을 쓰지 않는다."""
    text = (ROOT / name).read_text(encoding="utf-8")
    selected = re.search(
        r'\.stTabs\s+\[role="tab"\]\[aria-selected="true"\]\s*\{(.*?)\}', text, re.S
    ).group(1)
    assert "inset" not in selected
    assert "#60a5fa" not in selected
    assert "border-bottom" not in selected
    # 최신 Streamlit의 react-aria 선택 인디케이터(선택 탭 밑줄)도 숨긴다
    assert '.stTabs [class*="SelectionIndicator"] { display:none; }' in text
