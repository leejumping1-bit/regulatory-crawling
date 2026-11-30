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
