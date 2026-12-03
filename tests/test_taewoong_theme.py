"""아이보리 페이지 바탕은 유지하고, 안쪽 색상은 예전 버전(백업 64ce7bd) 팔레트로 복원."""
import tomllib
from pathlib import Path

import re

import pytest

ROOT = Path(__file__).resolve().parents[1]
APPS = ['app.py', 'employee_app.py']


@pytest.mark.parametrize('name', APPS)
def test_apps_use_pretendard_and_old_palette(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert 'pretendardvariable-dynamic-subset.min.css' in text
    assert "'Pretendard Variable', Pretendard, 'Noto Sans KR'" in text
    # 페이지 바탕은 아이보리 유지
    assert '.stApp { background:#FAF8F3;' in text
    # 예전 버전 팔레트: 틸 #168dcc, 진한 틸 #126a9c, 선택 탭 파랑 #1d4ed8
    for color in ('#168dcc', '#126a9c', '#1d4ed8'):
        assert color in text
    assert 'color:var(--amber)' in text  # ★ / Manufacturer obligation stays high-contrast
    # 태웅 그린 강조색은 페이지 안쪽에서 더 이상 쓰지 않는다
    assert '#C7D701' not in text


@pytest.mark.parametrize('name', APPS)
def test_apps_define_the_same_theme_block(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert '.rw-topbar::before' in text
    assert '.stTabs [role="tab"][aria-selected="true"]' in text
    # 선택 탭 아래에 붙던 하늘색 하단 바(#60a5fa inset)는 제거된 상태를 유지한다
    assert 'inset 0 -3px 0' not in text


@pytest.mark.parametrize('name', APPS)
def test_top_title_bar_is_white_card_with_blue_border_and_dark_text(name):
    """상단 타이틀 바는 흰 카드 + 파란 테두리이고, 글자는 짙은 남색으로 대비를 준다."""
    text = (ROOT / name).read_text(encoding='utf-8')
    topbar = re.search(r'\n\.rw-topbar \{(.*?)\}', text, re.S).group(1)
    assert 'background:#fff;' in topbar
    assert 'border:1px solid #e0eaf2' in topbar
    assert 'border-bottom:3px solid var(--teal)' in topbar
    # 짙은 남색 제목 / 회색 메타 텍스트
    assert 'color:var(--navy-900)' in topbar
    assert 'color:#5e7896' in text  # .rw-brand p
    assert 'color:#506c88' in text  # .rw-topbar-meta


@pytest.mark.parametrize('name', APPS)
def test_titles_and_tabs_are_bold_and_clear(name):
    text = (ROOT / name).read_text(encoding='utf-8')
    assert '.stApp h1, .stApp h2 { font-weight:800; color:var(--navy-900); }' in text
    assert 'font-size:23px' in text and 'font-weight:800; letter-spacing:-0.015em' in text  # .rw-brand h1
    panel_h2 = re.search(r'\n\.rw-panel-head h2 \{(.*?)\}', text, re.S).group(1)
    assert 'font-weight:800' in panel_h2
    # 탭 키: 기본 700, 선택 탭 800
    tab = re.search(r'\n\.stTabs \[role="tab"\] \{(.*?)\}', text, re.S).group(1)
    assert 'font-weight:700' in tab
    selected = re.search(r'\n\.stTabs \[role="tab"\]\[aria-selected="true"\] \{(.*?)\}', text, re.S).group(1)
    assert 'font-weight:800' in selected


def test_streamlit_theme_keeps_ivory_page_and_white_widgets():
    config = tomllib.loads((ROOT / '.streamlit' / 'config.toml').read_text(encoding='utf-8'))
    theme = config['theme']
    assert theme['base'] == 'light'
    assert theme['backgroundColor'] == '#FAF8F3'
    assert theme['secondaryBackgroundColor'] == '#FFFFFF'
    assert theme['textColor'] == '#111827'
    assert theme['primaryColor'] == '#168dcc'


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
