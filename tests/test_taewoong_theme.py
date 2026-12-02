"""White background with Taewoong Medical green/blue theme and clean typography."""
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
APPS = ['app.py', 'employee_app.py']


@pytest.mark.parametrize('name', APPS)
def test_apps_use_pretendard_and_brand_colors(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert 'pretendardvariable-dynamic-subset.min.css' in text
    assert "'Pretendard Variable', Pretendard, 'Noto Sans KR'" in text
    assert '.stApp { background:#FFFFFF;' in text
    # Taewoong Medical colors: site navy #183686, logo sky blue #299AD7, logo lime #C7D701
    for color in ('#183686', '#299AD7', '#C7D701'):
        assert color in text
    assert 'color:var(--amber)' in text  # ★ / Manufacturer obligation stays high-contrast


@pytest.mark.parametrize('name', APPS)
def test_apps_define_the_same_theme_block(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert '.rw-topbar::before' in text
    assert '.stTabs [role="tab"][aria-selected="true"]' in text
    assert 'box-shadow:inset 0 -3px 0 #C7D701' in text


def test_streamlit_theme_is_clean_white():
    config = tomllib.loads((ROOT / '.streamlit' / 'config.toml').read_text(encoding='utf-8'))
    theme = config['theme']
    assert theme['base'] == 'light'
    assert theme['backgroundColor'] == '#FFFFFF'
    assert theme['secondaryBackgroundColor'] == '#F4F8FB'
    assert theme['textColor'] == '#111827'
    assert theme['primaryColor'] in {'#183686', '#299AD7', '#C7D701'}
