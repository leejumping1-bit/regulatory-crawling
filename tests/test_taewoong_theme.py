"""Ivory background with Taewoong Medical green/blue theme and clean typography."""
import tomllib
from pathlib import Path

import re

import pytest

ROOT = Path(__file__).resolve().parents[1]
APPS = ['app.py', 'employee_app.py']


@pytest.mark.parametrize('name', APPS)
def test_apps_use_pretendard_and_brand_colors(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert 'pretendardvariable-dynamic-subset.min.css' in text
    assert "'Pretendard Variable', Pretendard, 'Noto Sans KR'" in text
    # Soft ivory page background instead of harsh pure white
    assert '.stApp { background:#FAF8F3;' in text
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


LIGHT_SKY_BLUES = ('#F2F9FE', '#E8F4FC', '#DCEEFB')


@pytest.mark.parametrize('name', APPS)
def test_top_title_bar_is_light_sky_blue_with_dark_text(name):
    """상단 타이틀 바는 연한 하늘색 그라데이션이고, 글자는 짙은 네이비로 대비를 준다."""
    text = (ROOT / name).read_text(encoding='utf-8')
    topbar = re.search(r'\n\.rw-topbar \{(.*?)\}', text, re.S).group(1)
    assert 'linear-gradient' in topbar
    for color in LIGHT_SKY_BLUES:
        assert color in text
    assert 'border:1px solid var(--tw-sky-line)' in topbar
    # 짙은 네이비 글자 — 연한 하늘색 위에서 읽히도록
    assert 'color:#0F2445' in topbar
    assert 'color:#0B2149' in text  # .rw-brand h1


@pytest.mark.parametrize('name', APPS)
def test_titles_and_tabs_are_bold_and_clear(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert '.stApp h1, .stApp h2 { font-weight:800; color:#0F2445; }' in text
    assert 'font-size:23px' in text and 'font-weight:800; letter-spacing:-0.015em' in text  # .rw-brand h1
    panel_h2 = re.search(r'\n\.rw-panel-head h2 \{(.*?)\}', text, re.S).group(1)
    assert 'font-weight:800' in panel_h2
    # 탭 키: 기본 700, 선택 탭 800
    tab = re.search(r'\n\.stTabs \[role="tab"\] \{(.*?)\}', text, re.S).group(1)
    assert 'font-weight:700' in tab
    selected = re.search(r'\n\.stTabs \[role="tab"\]\[aria-selected="true"\] \{(.*?)\}', text, re.S).group(1)
    assert 'font-weight:800' in selected


def test_streamlit_theme_is_soft_ivory():
    config = tomllib.loads((ROOT / '.streamlit' / 'config.toml').read_text(encoding='utf-8'))
    theme = config['theme']
    assert theme['base'] == 'light'
    assert theme['backgroundColor'] == '#FAF8F3'
    assert theme['secondaryBackgroundColor'] == '#F3F2EC'
    assert theme['textColor'] == '#111827'
    assert theme['primaryColor'] in {'#183686', '#299AD7', '#C7D701'}


@pytest.mark.parametrize('name', APPS)
def test_ledger_columns_have_fixed_widths_for_category_and_obligation(name):
    """문서 분류·Manufacturer obligation·발행처 columns get fixed pixel widths."""
    text = (ROOT / name).read_text(encoding='utf-8')
    for rule in (
        '.reg-table th:nth-child(5) { width:116px; }',
        '.reg-table th:nth-child(9) { width:100px; }',
        '.reg-table th:nth-child(10) { width:104px; }',
    ):
        assert rule in text
    # widths live in CSS, not as inline percentage styles that fight table-layout:fixed
    assert '<th style="width:' not in text
    assert '.reg-table { width: 100%; min-width:1240px;' in text


@pytest.mark.parametrize('name', APPS)
def test_wide_page_container(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert 'max-width: 1600px' in text
