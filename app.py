from html import escape
import streamlit as st
import pandas as pd
import io
import textwrap
import requests
from datetime import date, datetime, timezone
from urllib.parse import urlsplit

from collectors.store import load_regulations
from crawler import AUTO_AGENCIES
from collectors.mfds_pdf_display import evidence_for_item, load_evidence_images
import importlib
import app_logic
# Streamlit can retain imported modules across a hot deployment; reload helpers
# before importing names added in the same release.
importlib.reload(app_logic)
from app_logic import (
    monthly_report_html,
    filter_by_month,
    effective_publisher,
    display_publisher,
    publisher_label,
    filter_by_publisher,
    filter_by_tab,
    sort_ledger_for_display,
    build_month_options,
    is_standing_or_pre_2026,
    ledger_publish_date,
    ledger_update_date,
    tab_counts,
    category_counts,
    doc_category_of,
    view_tab_of,
    estimate_export_row_height,
    extract_core_content,
    summary_headline,
    summary_kind,
    strip_meta_notices,
    display_doc_no,
    mdsap_source_messages,
    anvisa_status_messages,
)
from collectors.applicability import VIEW_GENERAL, VIEW_TAEWOONG

PERMANENT_UPDATE_WORKFLOW_URL = (
    "https://github.com/leejumping1-bit/regulatory-crawling/"
    "actions/workflows/scheduled_crawl.yml"
)

st.set_page_config(
    page_title="국내외 규격 및 가이던스 업데이트 검토대장",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def render_html(html: str):
    """Streamlit 마크다운은 4칸 이상 들여쓰기된 줄을 코드블록으로 인식해 HTML을
    그대로 문자로 출력해버리는 버그가 있다. 각 줄의 선행 공백을 제거해서 방지한다."""
    flat = "\n".join(line.strip() for line in html.strip().splitlines())
    st.markdown(flat, unsafe_allow_html=True)


def render_mfds_pdf_evidence(ui, item):
    evidence = evidence_for_item(item)
    if evidence is None:
        return
    ui.markdown('**식약처 공식 신구조문대비표 원본**')
    ui.caption('대비표 시작 쪽부터 PDF 마지막 쪽까지 표시하므로 표 외 내용이 포함될 수 있습니다.')
    ui.link_button('공식 첨부 PDF', evidence['source_url'])
    try:
        images = load_evidence_images(item, evidence)
        for number, image in images:
            ui.image(image, caption=f'공식 PDF {number}쪽', use_container_width=True)
    except Exception:
        ui.warning('공식 PDF 이미지 표시 실패: 원본 접근 또는 무결성 검증에 실패했습니다. 공식 첨부 PDF를 확인하세요.')


def render_revision_evidence(ui, item):
    """Display collector-supplied evidence; never infer changes from missing data."""
    evidence = item.get("revision_evidence")
    if not isinstance(evidence, dict):
        ui.info("개정 내역이 검증되지 않았습니다. 공식 원문을 확인하세요.")
        return

    def valid_url(value):
        if not isinstance(value, str):
            return False
        try:
            parts = urlsplit(value)
            return parts.scheme in ("http", "https") and bool(parts.hostname)
        except ValueError:
            return False

    current = evidence.get("current_url")
    previous = evidence.get("previous_url")
    status = evidence.get("status")
    sections = evidence.get("sections")
    sections = sections if isinstance(sections, list) else []
    sections = [s for s in sections if isinstance(s, dict)
                and isinstance(s.get("quote"), str) and s["quote"].strip()]
    explanation = evidence.get("explanation")

    if status == "revision_history" and valid_url(current) and sections:
        ui.markdown("**공식 개정 이력 원문**")
        for section in sections:
            if isinstance(section.get("title"), str) and section["title"].strip():
                ui.text(section["title"])
            ui.text(section["quote"])
        ui.link_button("개정 이력 출처 (현재 공식 문서)", current)
    elif (status == "verified_comparison" and evidence.get("previous_available") is True
          and valid_url(previous) and valid_url(current)
          and isinstance(explanation, str) and explanation.strip()):
        ui.markdown("**공식 이전·현재 버전 대조 결과**")
        ui.text(explanation)
        ui.link_button("이전 버전 출처", previous)
        ui.link_button("현재 버전 출처", current)
    elif (status == "archived_comparison" and valid_url(current) and valid_url(previous)
          and isinstance(evidence.get("changes"), list) and evidence["changes"]):
        ui.markdown("**개정 내용 — 외부 보관본과 공식 현행본 비교**")
        ui.caption("이전 자료는 발행기관 사이트가 아닌 외부 보관본이며, 발행기관 사이트의 이전 버전 확인은 완료되지 않았습니다.")
        if isinstance(explanation, str) and explanation.strip():
            ui.markdown("**확인된 주요 변경**")
            ui.text(explanation)
        for change in evidence["changes"]:
            if isinstance(change, dict):
                ui.markdown(f"**이전 (외부 보관본, {change.get('before_page', '?')}쪽)**")
                ui.text(str(change.get("before", "")))
                ui.markdown(f"**현재 (공식 문서, {change.get('after_page', '?')}쪽)**")
                ui.text(str(change.get("after", "")))
        ui.link_button("외부 보관본 출처", previous)
        ui.link_button("현재 공식 문서 출처", current)
        ui.warning("이전 버전 확인 실패 — 발행기관 사이트 검색이 완료되지 않았습니다.")
    elif status == "discovery_incomplete":
        ui.warning("이전 버전 확인 실패 — 공식 사이트 검색이나 원문 검증을 완료하지 못했습니다.")
        ui.caption("과거 이력 확인 실패: 변경 여부를 단정할 수 없습니다.")
        if valid_url(current):
            ui.link_button("현재 버전 출처", current)
    else:
        ui.info("개정 내역이 검증되지 않았습니다. 공식 원문을 확인하세요.")
        if valid_url(current):
            ui.link_button("현재 버전 출처", current)

    if evidence.get("previous_available") is False and status != "archived_comparison":
        ui.warning("이전 버전: 찾을 수 없음")
        ui.caption("이전 버전이 없어 직접 대조할 수 없습니다. 자료가 없다는 사실만으로 변경 여부를 단정할 수 없습니다.")


st.markdown(textwrap.dedent("""
<style>
@import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/variable/pretendardvariable-dynamic-subset.min.css');
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;600;700;900&family=IBM+Plex+Mono:wght@400;500;600&display=swap');

:root {
  /* 태웅메디칼 브랜드 컬러 — 공식 사이트/로고에서 확인: 네이비 #183686, 스카이블루 #299AD7, 라임그린 #C7D701 */
  --navy-950:#0B1A3A; --navy-900:#10214A; --navy-800:#183686;
  --slate-100:#F4F8FB; --slate-200:#EAF2F9; --slate-300:#DCE6F1; --slate-500:#5B6B7E;
  --teal:#183686; --teal-dark:#122A6B; --amber:#556800;
  --tw-navy:#183686; --tw-navy-deep:#122A6B; --tw-blue:#299AD7;
  --tw-blue-soft:#EAF4FC; --tw-blue-line:#C9DDF2;
  --tw-green:#C7D701; --tw-green-ink:#556800; --tw-green-soft:#F5F9DF; --tw-green-line:#DDE8A8;
  /* 상단 타이틀 바 — 스카이블루(#299AD7)를 연하게 푼 톤 */
  --tw-sky-50:#F2F9FE; --tw-sky-100:#E8F4FC; --tw-sky-200:#DCEEFB; --tw-sky-line:#BFDDF3;
  --ink:#111827; --ink-soft:#44546A; --line:#DCE6F1;
  /* 아이보리 배경 — 순백 대신 눈이 편한 따뜻한 톤 */
  --ivory:#FAF8F3; --ivory-surface:#FDFCF8; --ivory-tint:#F3F2EC; --ivory-line:#E6E1D3;
}

html, body, [class*="css"], .stApp, .stApp p, .stApp li, .stApp button, .stApp input,
.stApp textarea, .stApp label, .stApp [data-baseweb="select"], .stApp [data-baseweb="input"],
.rw-topbar, .rw-panel-head, .reg-table, .monthly-table, .summary-card, .stTabs [role="tab"] {
  font-family:'Pretendard Variable', Pretendard, 'Noto Sans KR', 'Apple SD Gothic Neo', 'Malgun Gothic', system-ui, sans-serif;
  -webkit-font-smoothing:antialiased; -moz-osx-font-smoothing:grayscale;
}
.stApp { background:#FAF8F3; color:var(--ink); }
#MainMenu, footer, header[data-testid="stHeader"] { visibility: visible; }
.block-container { padding-top: 1.4rem; max-width: 1600px; padding-left: 2rem; padding-right: 2rem; }
@media (max-width: 1000px) { .block-container { padding-left: 1rem; padding-right: 1rem; } }
.stApp h1, .stApp h2, .stApp h3, .stApp h4 { letter-spacing:-0.02em; color:var(--navy-900); }
.stApp h1, .stApp h2 { font-weight:800; color:#0F2445; }
.stApp h3, .stApp h4 { font-weight:700; color:#16305C; }

/* Tab navigation — 아이보리 바탕 + 태웅 블루/그린 */
.stTabs [role="tablist"] { gap:8px; overflow-x:auto; padding:4px 2px; }
.stTabs [role="tab"] {
  background:var(--ivory-surface); color:#14315C; border:1px solid var(--ivory-line);
  border-radius:10px; padding:10px 16px; height:auto; min-height:44px;
  font-weight:700; letter-spacing:.01em; white-space:nowrap; box-shadow:0 1px 2px rgba(16,33,74,.05);
}
.stTabs [role="tab"]:hover { background:var(--tw-blue-soft); color:var(--tw-navy); border-color:#9CC3E4; }
.stTabs [role="tab"][aria-selected="true"] { background:#183686; color:#fff; border-color:#183686; font-weight:800; letter-spacing:.01em; box-shadow:inset 0 -3px 0 #C7D701, 0 2px 6px rgba(24,54,134,.18); }
.stTabs [role="tab"][aria-selected="true"]:hover { background:#122A6B; color:#fff; border-color:#122A6B; }
.stTabs [role="tab"]:focus-visible { outline:3px solid #299AD7; outline-offset:2px; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] { display:none; }

/* 상단 배너 */
.rw-topbar {
  position:relative; overflow:hidden;
  background:linear-gradient(135deg,var(--tw-sky-50) 0%,var(--tw-sky-100) 52%,var(--tw-sky-200) 100%);
  border:1px solid var(--tw-sky-line); border-radius:12px;
  padding:22px 24px 20px; margin-bottom:18px; color:#0F2445;
  display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:12px;
  box-shadow:0 2px 8px rgba(41,154,215,.12);
}
.rw-topbar::before { content:""; position:absolute; top:0; left:0; right:0; height:4px; background:linear-gradient(90deg,#183686 0%,#299AD7 55%,#C7D701 100%); }
.rw-brand { display:flex; align-items:center; gap:14px; }
.rw-brand h1 { font-family:'Pretendard Variable', Pretendard, 'Noto Sans KR', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif !important; font-size:23px; margin:0 0 3px; font-weight:800; letter-spacing:-0.015em; line-height:1.4; color:#0B2149; }
.rw-brand p { margin:0; font-size:12.5px; font-weight:500; color:#3E5B7A; font-family:'IBM Plex Mono',monospace; letter-spacing:.01em; }
.rw-topbar-meta { font-size:14px; font-weight:500; color:#2B4767; text-align:right; line-height:1.5; }

/* 컨트롤바(월선택/다운로드/수동업데이트) */
.rw-controlbar-label { font-size:14px; font-weight:700; color:#33445C; margin-bottom:4px; letter-spacing:-0.005em; }

/* 패널 헤더 */
.rw-panel-head { display:flex; align-items:center; gap:10px; margin: 4px 0 10px; }
.rw-panel-head h2 { font-family:'Pretendard Variable', Pretendard, 'Noto Sans KR', 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif !important; font-size:19px; margin:0; font-weight:800; letter-spacing:-0.01em; color:#0F2445; }
.rw-panel-head h2::before { content:""; display:inline-block; width:5px; height:17px; border-radius:3px; background:linear-gradient(180deg,#C7D701 0%,#299AD7 100%); margin-right:9px; vertical-align:-2px; }
.rw-panel-head .rw-subtle { font-size:14px; font-weight:400; color:var(--ink-soft); }
.rw-step {
  font-family:'IBM Plex Mono',monospace; font-size:11px; font-weight:600; color:var(--tw-navy);
  background:var(--tw-blue-soft); border:1px solid var(--tw-blue-line); border-radius:6px; padding:3px 7px;
}

/* 카드(container border) 스타일 */
div[data-testid="stVerticalBlockBorderWrapper"] {
  background:var(--ivory-surface); border:1px solid var(--ivory-line) !important; border-radius:12px !important;
  box-shadow:0 1px 3px rgba(16,33,74,.05); padding: 4px;
}

/* 버튼 - 태웅 네이비 */
.stButton>button, .stDownloadButton>button, .stLinkButton a {
  background:var(--tw-navy); color:#fff; border:1px solid var(--tw-navy); border-radius:8px; font-weight:600;
}
.stButton>button:hover, .stDownloadButton>button:hover, .stLinkButton a:hover {
  background:var(--tw-navy-deep); border-color:var(--tw-navy-deep); color:#fff;
}
.stButton>button:focus-visible, .stDownloadButton>button:focus-visible, .stLinkButton a:focus-visible {
  outline:3px solid var(--tw-blue); outline-offset:2px;
}

.reg-table-container { width: 100%; overflow-x: auto; margin-bottom: 6px; }
.reg-table { width: 100%; min-width:1240px; table-layout: fixed; border-collapse: collapse; font-size: 12.8px; background:#FDFCF8; }
.reg-table th {
  background:#F1F3E7; color:#132A57; font-weight:700; text-align:center;
  vertical-align:middle; padding:10px 5px; border:1px solid #E2E4D3; border-bottom:2px solid var(--tw-blue);
  white-space:normal; overflow-wrap:anywhere; font-size:11.5px;
}
.reg-table td {
  text-align:center; vertical-align:middle; padding:9px 5px; border:1px solid #E7E8DA;
  word-break:keep-all; overflow-wrap:anywhere; white-space:normal; line-height:1.55;
}
.reg-table td.date-cell { white-space:nowrap; }
.reg-table td.title-cell { text-align:left; }
.reg-table td.title-cell a { color:#133C8F; text-decoration:underline; text-underline-offset:2px; font-weight:600; }
.reg-table td.title-cell a:hover { color:var(--tw-navy-deep); }
.reg-table tr:hover td { background:#F5F5EB; }
.reg-table td:first-child { font-weight:700; color:var(--tw-navy); }
/* 열 폭 고정 — '문서 분류'·'Manufacturer obligation'·발행처가 줄바꿈 없이 한 줄에 들어가도록 */
.reg-table th:nth-child(1) { width:46px; }
.reg-table th:nth-child(2), .reg-table th:nth-child(3), .reg-table th:nth-child(4) { width:108px; }
.reg-table th:nth-child(5) { width:116px; }
.reg-table th:nth-child(6) { width:156px; }
.reg-table th:nth-child(7) { width:auto; }
.reg-table th:nth-child(8) { width:124px; }
.reg-table th:nth-child(9) { width:100px; }
.reg-table th:nth-child(10) { width:104px; }
.reg-table td:nth-child(1), .reg-table td:nth-child(5), .reg-table td:nth-child(9), .reg-table td:nth-child(10) { white-space:nowrap; }
.reg-scope-tag { display:inline-block; font-size:11px; font-weight:600; padding:2px 8px; border-radius:99px; background:var(--tw-green-soft); color:#4E5F00; border:1px solid var(--tw-green-line); }
.reg-category-tag { display:inline-block; font-size:10.5px; font-weight:600; padding:2px 6px; border-radius:6px; background:var(--tw-blue-soft); color:#123A6B; border:1px solid var(--tw-blue-line); white-space:nowrap; }

.monthly-report { font-family:'Pretendard Variable', Pretendard, 'Noto Sans KR', sans-serif; color:#132846; }
.monthly-report h2 { font-family:'Pretendard Variable', Pretendard, 'Noto Sans KR', sans-serif !important; font-size:21px !important; font-weight:800; letter-spacing:-0.01em; color:#0F2445; line-height:1.4; margin:0 0 10px; padding-left:10px; border-left:5px solid var(--tw-blue); }
.monthly-footnote { color:#5B6B7E; font-size:11px; margin:4px 0 8px; }
.monthly-table-container { max-height:680px; overflow:auto; width:100%; }
.monthly-table { width:100%; min-width:700px; table-layout:fixed; border-collapse:collapse; background:#FDFCF8; font-size:12px; line-height:1.45; }
.monthly-table td:nth-child(2) { font-size:10px; }
.monthly-table th, .monthly-table td { border:1px solid #E7E8DA; padding:5px 6px; vertical-align:middle; text-align:center; overflow-wrap:anywhere; }
.monthly-table td:nth-child(4), .monthly-table td:nth-child(5) { text-align:left; }
.monthly-table tbody tr { background:#FDFCF8; }
.monthly-table th { position:sticky; top:0; background:#F1F3E7; color:#173958; font-size:11px; z-index:1; }
.monthly-table th:not(:last-child) { font-size:13px; }
.monthly-table th:nth-child(1) { width:4%; } .monthly-table th:nth-child(2) { width:11%; }
.monthly-table th:nth-child(3) { width:10%; } .monthly-table th:nth-child(4) { width:22%; }
.monthly-table th:nth-child(5) { width:41%; } .monthly-table th:nth-child(6) { width:12%; }
.monthly-note { color:#1F6FA8; font-size:11px; margin-top:3px; }
.monthly-warning { color:#8A4B00; font-weight:600; font-size:11px; margin-top:3px; }
.summary-card { background:linear-gradient(180deg,#FCFAF4 0%,#F5F3EA 100%); border-left:4px solid var(--tw-navy); padding:16px; border-radius:0 10px 10px 0; margin-bottom:6px; }
.summary-card h4 { font-size:19px; font-weight:800; letter-spacing:-0.01em; line-height:1.5; margin:0 0 12px; color:#0B2149; }
.summary-card p { font-size:16px; line-height:1.8; overflow-wrap:anywhere; word-break:keep-all; color:#1F2C42; }
.summary-card .summary-text { font-size:16px; line-height:1.8; color:#17243A; }
.summary-card .summary-headline { font-size:16px; font-weight:600; line-height:1.7; color:#17243A; background:#EEF3FB; border-radius:8px; padding:10px 12px; }

.stApp [data-testid="stCaptionContainer"] { color:var(--slate-500); }
.stApp [data-testid="stExpander"] details { border:1px solid var(--ivory-line); border-radius:10px; background:var(--ivory-surface); }
</style>
"""), unsafe_allow_html=True)

DEFAULT_SINCE = "2026-01"
REMOTE_DATA_URL = (
    "https://raw.githubusercontent.com/leejumping1-bit/regulatory-crawling/"
    "main/data/regulations.json"
)


REMOTE_MDSAP_STATUS_URL = REMOTE_DATA_URL.rsplit("/", 1)[0] + "/mdsap_status.json"


@st.cache_data(ttl=60)
def _load_mdsap_status():
    # Never substitute the app's local file for the durable remote status.
    try:
        response = requests.get(REMOTE_MDSAP_STATUS_URL, timeout=15, headers={"Accept": "application/json"})
        response.raise_for_status()
        value = response.json()
        if not isinstance(value, dict) or value.get("status") not in ("ok", "error"):
            raise ValueError("invalid status")
        checked = datetime.fromisoformat(value["checked_at"])
        if checked.utcoffset() is None:
            raise ValueError("timestamp must have a timezone")
        return value
    except Exception:
        return None


@st.cache_data(ttl=60)
def _load_anvisa_status():
    try:
        response = requests.get(REMOTE_DATA_URL.rsplit("/", 1)[0] + "/anvisa/status.json", timeout=15)
        response.raise_for_status()
        value = response.json()
        return value if isinstance(value, dict) else None
    except Exception:
        return None


@st.cache_data(ttl=60)
def _load():
    """Use the GitHub Actions artifact as the app's source of truth."""
    try:
        response = requests.get(
            REMOTE_DATA_URL,
            timeout=15,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        remote_data = response.json()
        if not isinstance(remote_data, list):
            raise ValueError("remote regulations payload is not a list")
        return remote_data, "github-main"
    except Exception as exc:
        print(f"[app] remote dataset unavailable; using local fallback: {exc}")
        return load_regulations(), "local-fallback"


data, data_source = _load()


# ==================== 상단 배너 ====================
render_html(f"""
<div class="rw-topbar">
  <div class="rw-brand">
    <div>
      <h1>국내외 규격 및 가이던스 업데이트 검토대장</h1>
      <p>Global Regulatory &amp; Standards Watch — Gap Analysis Console</p>
    </div>
  </div>
  <div class="rw-topbar-meta">수집 항목 {len(data)}건 · 태웅메디칼 {tab_counts(data)[VIEW_TAEWOONG]}건 · 종합 탭은 태웅 포함 전체 {tab_counts(data)[VIEW_GENERAL]}건 · 수집 대상 {len(AUTO_AGENCIES) + 1}개 (기관·프로그램, ANVISA 별도 수집 포함)</div>
</div>
""")

# ==================== 상단 컨트롤바 ====================
ctrl1, ctrl2, ctrl3, ctrl4 = st.columns([1.35, 1.35, 1.4, 1.4])

month_options = build_month_options(data)

with ctrl1:
    st.markdown('<div class="rw-controlbar-label">📅 조회 월 선택 (기본: 전체)</div>', unsafe_allow_html=True)
    selected_month = st.selectbox("조회 월", month_options, index=0, label_visibility="collapsed")

publisher_options = ["전체"] + sorted({effective_publisher(item) for item in data})

with ctrl2:
    st.markdown('<div class="rw-controlbar-label">🏢 발행처 선택 (기본: 전체)</div>', unsafe_allow_html=True)
    selected_publisher = st.selectbox("발행처", publisher_options, index=0, format_func=publisher_label, label_visibility="collapsed")

filtered_data = sort_ledger_for_display(
    filter_by_publisher(filter_by_month(data, selected_month), selected_publisher)
)

with ctrl3:
    st.markdown('<div class="rw-controlbar-label">📥 검토대장 다운로드</div>', unsafe_allow_html=True)
    if filtered_data:
        export_rows = []
        for item in filtered_data:
            core_content = extract_core_content(item.get("summary"))
            obligation = item.get("manufacturer_obligation", item.get("sop_required")) or ""
            publish_cell = ledger_publish_date(item)
            update_cell = ledger_update_date(item)
            export_rows.append({
                "No.": item["no"],
                "고시일 Published Date": "" if publish_cell == "-" else publish_cell,
                "개정·업데이트일 Revision or update date": "" if update_cell == "-" else update_cell,
                "시행일 Effectiveness Date": item.get("effective_date") or "",
                "발행처 Published by": display_publisher(item) if item.get("publisher") else "",
                "규격 및 가이던스 번호 Regulation & Guidance No.": display_doc_no(item),
                "제목 Title": item.get("title") or "",
                "내용요약 Summary": item.get("summary") or "",
                "적용 범위 Scope": item.get("scope") or "",
                "문서 분류": doc_category_of(item),
                "탭 구분": "태웅메디칼" if view_tab_of(item) == VIEW_TAEWOONG else "종합",
                "Manufacturer obligation": (obligation + "\n[핵심 내용]\n" + core_content).strip()
                    if core_content else obligation,
            })
        df_export = pd.DataFrame(export_rows)
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="xlsxwriter") as writer:
            df_export.to_excel(writer, index=False, sheet_name="Sheet1")
            workbook = writer.book
            worksheet = writer.sheets["Sheet1"]
            base = workbook.add_format({
                "font_name": "맑은 고딕",
                "font_size": 9,
                "valign": "vcenter",
                "text_wrap": True,
                "border": 1,
                "border_color": "#D8E4F0",
            })
            centered = workbook.add_format({
                "font_name": "맑은 고딕",
                "font_size": 9,
                "align": "center",
                "valign": "vcenter",
                "text_wrap": True,
                "border": 1,
                "border_color": "#D8E4F0",
            })
            header = workbook.add_format({
                "font_name": "맑은 고딕",
                "font_size": 9,
                "bold": True,
                "font_color": "#FFFFFF",
                "bg_color": "#183686",
                "align": "center",
                "valign": "vcenter",
                "text_wrap": True,
                "border": 1,
                "border_color": "#122A6B",
            })
            worksheet.set_row(0, 30, header)
            worksheet.set_column("A:A", 6, centered)
            worksheet.set_column("B:D", 14, centered)
            worksheet.set_column("E:E", 18, centered)
            worksheet.set_column("F:F", 28, centered)
            worksheet.set_column("G:G", 48, centered)
            worksheet.set_column("H:H", 38, base)
            worksheet.set_column("I:I", 20, centered)
            worksheet.set_column("J:J", 14, centered)
            worksheet.set_column("K:K", 10, centered)
            worksheet.set_column("L:L", 58, centered)
            worksheet.autofilter(0, 0, len(df_export), len(df_export.columns) - 1)
            worksheet.freeze_panes(1, 0)
            widths = [6, 14, 14, 14, 18, 28, 48, 38, 20, 14, 10, 58]
            for excel_row, row_values in enumerate(df_export.itertuples(index=False, name=None), start=1):
                worksheet.set_row(
                    excel_row,
                    estimate_export_row_height(row_values, widths),
                )
            if hasattr(worksheet, "autofit"):
                worksheet.autofit()
                # Keep the readable layout even when a single long title tries
                # to turn the sheet into a horizontal scroll simulator.
                worksheet.set_column("F:F", 48, centered)
                worksheet.set_column("I:I", 20, centered)
                worksheet.set_column("L:L", 58, centered)
        st.download_button(
            "엑셀 다운로드",
            data=output.getvalue(),
            file_name=f"국내외_규격_및_가이던스_업데이트_검토_대장_{selected_month}_{publisher_label(selected_publisher)}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
    else:
        st.button("엑셀 다운로드", disabled=True, use_container_width=True)

with ctrl4:
    st.markdown('<div class="rw-controlbar-label">🔄 데이터 업데이트</div>', unsafe_allow_html=True)
    st.link_button(
        "갱신",
        PERMANENT_UPDATE_WORKFLOW_URL,
        use_container_width=True,
        help="GitHub Actions에서 Run workflow를 누르면 영구 데이터에 반영됩니다.",
    )

source_label = {
    "github-main": "GitHub main 영구 데이터 (백그라운드 수집 결과)",
    "local-fallback": "앱 로컬 fallback 데이터 (GitHub 접근 실패)",
}.get(data_source, data_source)
with st.expander("데이터 출처 및 수집 안내"):
    st.caption(
        f"데이터 출처: {source_label} · 확인시각: "
        f"{datetime.now(timezone.utc).astimezone().strftime('%Y-%m-%d %H:%M:%S %Z')}"
    )
    st.caption("MFDS는 robots.txt 상 자동접근 비권장 사이트이나, 비상업적 사내 QA 모니터링 목적으로 서버 부담을 최소화(요청 간 딜레이 적용)하며 수집합니다.")
    for message in mdsap_source_messages(_load_mdsap_status(), data):
        st.caption(message)
    for message in anvisa_status_messages(_load_anvisa_status()):
        st.caption(message)

if data_source == "local-fallback":
    st.warning("GitHub 데이터 접근 실패: 로컬 fallback 데이터를 표시합니다.")

def render_report_panel(tab_items):
    with st.container(border=True):
        render_html(monthly_report_html(tab_items, selected_month, selected_publisher)
                    .replace("<h2>월별 업데이트 요약 보고서</h2>", "", 1))


def render_ledger_panel(tab_items, number_note=None):
    # ==================== 1. 검토대장 ====================
    with st.container(border=True):
        rows_html = ""
        for item in tab_items:
            doc_no_clean = display_doc_no(item)
            manufacturer_obligation = item.get("manufacturer_obligation", item.get("sop_required")) or ""
            rows_html += (
                f'<tr>'
                f'<td>{item["no"]}</td>'
                f'<td class="date-cell">{ledger_publish_date(item)}</td>'
                f'<td class="date-cell">{ledger_update_date(item)}</td>'
                f'<td class="date-cell">{item.get("effective_date") or "-"}</td>'
                f'<td>{escape(str(display_publisher(item)))}</td>'
                f'<td>{doc_no_clean}</td>'
                f'<td class="title-cell"><a href="{item.get("url") or "#"}" target="_blank">{item["title"]}</a></td>'
                f'<td><span class="reg-scope-tag">{item.get("scope") or "-"}</span></td>'
                f'<td><span class="reg-category-tag">{escape(doc_category_of(item))}</span></td>'
                f'<td style="color:var(--amber);font-weight:bold;">{manufacturer_obligation}</td>'
                f'</tr>'
            )

        table_html = (
            '<div class="reg-table-container"><table class="reg-table"><thead><tr>'
            '<th>No.</th><th>고시일</th>'
            '<th>개정·업데이트일</th><th>시행일</th><th>발행처</th>'
            '<th>규격/가이던스 번호</th><th>제목 (클릭 시 이동)</th>'
            '<th>적용범위</th><th>문서 분류</th><th>Manufacturer<br>obligation</th>'
            f'</tr></thead><tbody>{rows_html}</tbody></table></div>'
        )
        render_html(table_html)
        standing_count = sum(1 for item in tab_items if is_standing_or_pre_2026(item))
        st.caption(f"조회 월: {selected_month} · 발행처: {publisher_label(selected_publisher)} · 총 {len(tab_items)}건")
        if standing_count:
            st.caption(
                f"고시일은 2026년 이후 발표분만 표시합니다. 2026년 이전 발표·상시 문서 "
                f"{standing_count}건은 고시일 없이 개정·업데이트일 최신순으로 하단에 모아 표시합니다."
            )
        if number_note:
            st.caption(number_note)

    st.markdown("<div style='height:18px'></div>", unsafe_allow_html=True)


def render_details_panel(tab_items, key_suffix):
    # ==================== 2. 요약 ====================
    with st.container(border=True):
        items_by_no = {item["no"]: item for item in reversed(tab_items)}
        selected_no = st.selectbox(
            "GAP 분석 및 세부 요약을 확인할 규격 [No.]를 선택하세요:",
            options=[item["no"] for item in tab_items],
            format_func=lambda x: f"No. {x} - {items_by_no[x]['title']}",
            key=f"details_no_{key_suffix}",
        )
        selected_item = items_by_no[selected_no]

        # "한줄 요약 : 핵심사항" — 상투적 안내 문구가 아니라 실제 핵심 문장을 먼저 보여준다.
        headline = summary_headline(selected_item.get("summary"))
        headline_html = (
            '<p><b>한줄 요약 : 핵심사항</b></p>'
            f'<p class="summary-headline">{escape(headline).replace(chr(10), "<br>")}</p>'
        ) if headline else ''
        # 저장된 요약의 상투적 안내 문구는 화면에 노출하지 않는다(원문 발췌·변경 사항만).
        raw_summary = str(selected_item.get("summary") or "")
        display_summary = strip_meta_notices(raw_summary) or raw_summary
        summary_html = (
            '<div class="summary-card">'
            f'<h4>📌 {escape(str(selected_item["title"]))}</h4>'
            f'<p><b>• 규격 번호:</b> {escape(str(display_doc_no(selected_item)))} '
            f'| <b>발행처:</b> {escape(str(display_publisher(selected_item)))}</p>'
            f'<p><b>• 적용 범위:</b> {escape(str(selected_item.get("scope") or "-"))} '
            f'| <b>문서 분류:</b> {escape(doc_category_of(selected_item))} '
            f'| <b>Manufacturer obligation:</b> <span style="color:var(--amber);font-weight:bold;">{escape(str(selected_item.get("manufacturer_obligation", selected_item.get("sop_required")) or "-"))}</span></p>'
            '<hr>'
            + headline_html
            + '<p><b>[요약 내용]</b></p>'
            f'<p class="summary-text">{escape(display_summary).replace(chr(10), "<br>")}</p>'
            '</div>'
        )
        render_html(summary_html)
        kind = summary_kind(selected_item.get("summary"))
        if kind == "ai":
            st.caption("AI 기반 요약: 원문 근거로 생성한 한국어 요약입니다.")
        elif kind == "rule_based":
            st.caption(
                "규칙기반 발췌 요약입니다. GEMINI_API_KEY(또는 OPENAI_API_KEY·ANTHROPIC_API_KEY)가 "
                "설정된 다음 수집 실행에서 최신 문서부터 AI 요약으로 자동 업그레이드됩니다."
            )
        if selected_item.get("date_note"):
            st.caption("날짜 기준: " + str(selected_item["date_note"]))
        if selected_item.get("document_status") in ("draft", "final"):
            st.caption("문서 상태: " + ("초안" if selected_item["document_status"] == "draft" else "최종 규칙·최종 안내"))
        source_type = (selected_item.get("summary_source") or {}).get("type")
        if source_type in {"official_abstract", "official_change_note", "third_party_extracted_official_revision_history"}:
            label = {"official_abstract": "공식 초록", "official_change_note": "공식 변경 설명", "third_party_extracted_official_revision_history": "공식 개정 이력(제3자 추출)"}[source_type]
            st.caption(f"요약 근거: {label}. 문서 전체 요약이나 신구 대조 결과는 아닙니다.")
        elif source_type in {"official_document_excerpt", "official_announcement"}:
            label = "공식 문서에서 추출한 내용" if source_type == "official_document_excerpt" else "공식 공지·설명"
            st.caption(f"요약 근거: {label}. 출처의 확인된 내용만 요약했습니다.")
            source_url = selected_item["summary_source"].get("url")
            if source_url and urlsplit(source_url).scheme == "https" and urlsplit(source_url).hostname in {"health.ec.europa.eu", "ec.europa.eu", "eur-lex.europa.eu"}:
                st.link_button("요약 출처 열기", source_url)
        if selected_item.get("summary_status") == "summary_unavailable":
            st.warning("한글 요약을 생성하지 못했습니다. 03 탭의 원문 링크에서 직접 확인해 주세요.")
        if selected_item.get("summary_pinned"):
            note = selected_item.get("summary_pinned_note")
            st.caption("수동 반영 요약: 자동 재수집에서 보호되는 항목입니다." + (f" ({note})" if note else ""))
            review = selected_item.get("summary_pinned_review_needed")
            if isinstance(review, dict):
                st.warning("고정한 요약 이후 새 공식 일자가 확인되었습니다"
                           f" (고정 기준 {review.get('pinned_source_date', '-')} → 수집 {review.get('crawl_event_date', '-')})."
                           " 요약을 다시 검토한 뒤 다시 고정하세요.")
        if selected_item.get("summary_retained_stale"):
            reason = selected_item.get("summary_retained_stale_reason")
            if reason == "generation_failed_or_deferred":
                st.warning("이번 원문의 한글 요약 생성이 실패하거나 미뤄져 이전 요약을 표시합니다. 현재 원문과 다를 수 있습니다.")
            else:
                st.warning("원문 재조회에 실패해 이전에 저장한 요약을 표시합니다. 최신 여부는 확인되지 않았습니다.")

    st.markdown("<div style='height:18px'></div>", unsafe_allow_html=True)

    # ==================== 3. 개정 이력 ====================
    with st.container(border=True):
        render_html('<div class="rw-panel-head"><span class="rw-step">03</span>'
                    '<h2>개정 이력 <span class="rw-subtle">— 공식 출처 기반</span></h2></div>')
        if selected_item.get("publisher") == "ANVISA (Brazil)":
            st.caption("영문 참고본의 직접 비교 결과입니다. 법령 개정 여부를 판정하지 않습니다. 최초 저장본은 과거 개정 이력이 아닙니다.")
            for message in anvisa_status_messages(_load_anvisa_status())[1:]:
                st.caption(message)
            comparison = selected_item.get("anvisa_comparison")
            if comparison:
                st.caption("영문본 차이 후보 · 감지시각: " + str(comparison.get("detected_at", "")))
                st.caption("발췌 표시: 최대 5개 차이와 각 1,600자까지 표시하며 나머지 원문과 차이는 생략될 수 있습니다. 페이지·조문 위치는 확인되지 않았습니다.")
                if comparison.get("omitted_changes") is not None:
                    st.caption("표시하지 않은 차이 구간: " + str(comparison["omitted_changes"]) + "개")
                for snippet in comparison.get("snippets", []):
                    st.text("이전 원문: " + snippet.get("before", ""))
                    st.text("현재 원문: " + snippet.get("after", ""))
            else:
                st.caption("저장된 영문본 차이 후보 없음 · 이전 이력은 확인되지 않았습니다.")
            st.link_button("ANVISA 영문 PDF 열기", selected_item["url"])
        else:
            render_revision_evidence(st, selected_item)
        render_mfds_pdf_evidence(st, selected_item)


def render_tab_panels(prefix, tab_items, number_note=None):
    """Render the three existing panels inside one top-level tab."""
    report_tab, ledger_tab, details_tab = st.tabs([
        "01. 월별 업데이트 요약 보고서",
        "02. 국내외 규격 및 가이던스 검토대장",
        "03. 업데이트 내용 요약 및 개정이력",
    ])
    if not tab_items:
        st.info("해당 조건의 데이터가 없습니다. 갱신을 통해 GitHub Actions에서 업데이트를 실행할 수 있습니다.")
        return
    with report_tab:
        render_report_panel(tab_items)
    with ledger_tab:
        render_ledger_panel(tab_items, number_note)
    with details_tab:
        render_details_panel(tab_items, prefix)


if not filtered_data:
    st.info("해당 조건의 데이터가 없습니다. 갱신을 통해 GitHub Actions에서 업데이트를 실행할 수 있습니다.")
    st.stop()

tab_totals = tab_counts(filtered_data)
taewoong_tab, general_tab = st.tabs([
    f"태웅메디칼 ({tab_totals[VIEW_TAEWOONG]}건)",
    f"종합 (태웅 외 제품 포함) ({tab_totals[VIEW_GENERAL]}건)",
])

with taewoong_tab:
    taewoong_items = filter_by_tab(filtered_data, VIEW_TAEWOONG)
    counts = category_counts(taewoong_items)
    render_html(
        '<div class="rw-panel-head"><h2>태웅메디칼 <span class="rw-subtle">— QMS·SOP·심사 대응 핵심 자료</span></h2></div>'
    )
    st.caption("이식형 스텐트·내시경 고주파 치료기·내시경 부속기기 관련 제품 규제와, MDSAP·EU MDR·한국 MFDS(약전 포함)·UK MHRA의 수평 규격/QMS·시험·표준 자료를 모읍니다.")
    st.caption("문서 분류: " + " · ".join(f"{name} {count}건" for name, count in sorted(counts.items(), key=lambda x: -x[1])))
    render_tab_panels(
        "taewoong", taewoong_items,
        number_note="No.는 종합 탭 전체 대장 기준 번호입니다. 태웅메디칼 항목만 표시하므로 번호 사이에 빈 구간이 있습니다. 대장 맨 아래 문서가 1번이고 위로 갈수록 커지며, 새 문서가 들어와도 기존 번호는 바뀌지 않고 가장 큰 번호가 붙습니다.",
    )

with general_tab:
    general_items = filter_by_tab(filtered_data, VIEW_GENERAL)
    counts = category_counts(general_items)
    render_html(
        '<div class="rw-panel-head"><h2>종합 <span class="rw-subtle">— 태웅메디칼 포함 전체 보관</span></h2></div>'
    )
    st.caption("태웅메디칼 적용 항목을 포함해 수집한 전체 자료를 No. 순서대로 보관합니다(맨 아래가 1번). 체외진단(IVDR) 전용 자료, 태웅 제품 키워드와 무관한 FDA 개별 품목 분류·면제, 예외사용 승인 대장 등 참고 목록도 여기에 함께 표시합니다.")
    st.caption("문서 분류: " + " · ".join(f"{name} {count}건" for name, count in sorted(counts.items(), key=lambda x: -x[1])))
    render_tab_panels(
        "general", general_items,
        number_note="태웅메디칼 항목까지 포함한 전체 대장을 No. 내림차순으로 표시합니다. 대장 맨 아래가 1번이고 위로 갈수록 커지며, 새 문서가 들어와도 기존 번호는 그대로 두고 가장 큰 번호만 붙습니다. 조회 월·발행처 필터를 적용하면 조건에 맞는 번호만 남고, No.는 전체 대장 기준 번호입니다.",
    )



st.markdown(
    "<p style='text-align:center;font-size:11px;color:var(--slate-500);padding:14px 0;'>"
    "데이터 출처: MFDS · MDCG(EU) · FDA(US) · MHRA(UK) · MDSAP AU · TGA(AU) · Health Canada · PMDA(JP) · ANVISA(Brazil, 영문 참고본). "
    "각 항목의 원문 링크에서 최종 확인하시기 바랍니다.</p>",
    unsafe_allow_html=True,
)
