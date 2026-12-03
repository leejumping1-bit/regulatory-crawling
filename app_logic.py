"""Pure UI data-selection helpers used by the Streamlit app."""

import re

from collectors.applicability import (
    TAB_LABELS,
    VIEW_GENERAL,
    VIEW_TAEWOONG,
    classify as classify_item,
)


def view_tab_of(item):
    """Return the stored tab, classifying old rows that predate the field."""
    value = item.get("view_tab")
    if value in (VIEW_TAEWOONG, VIEW_GENERAL):
        return value
    return classify_item(item)["view_tab"]


def doc_category_of(item):
    value = item.get("doc_category")
    if isinstance(value, str) and value.strip():
        return value
    return classify_item(item)["doc_category"]


def display_no(item):
    """Return the ledger number (the stored ``no``) as an integer when possible."""
    try:
        return int(item.get("no"))
    except (TypeError, ValueError):
        return None


def sort_for_ledger(data):
    """Order the ledger by the canonical ``no``, highest first.

    ``no`` 는 대장 맨 아래가 1번이고 위로 갈수록 커지므로, 내림차순으로 놓으면
    최신 문서가 맨 위에 온다. 번호는 고정이므로 이 순서가 곧 문서가 들어온 순서다.
    Rows without a numeric ``no`` keep their relative order at the end instead
    of breaking the sort.
    """
    items = list(data)
    return sorted(items, key=lambda item: (display_no(item) is None,
                                           -(display_no(item) or 0)))


def filter_by_tab(data, tab):
    """Return the items shown in the given top-level tab, ledger-ordered.

    ``태웅메디칼`` keeps only the items classified for Taewoong Medical.
    ``종합 (태웅 외 제품 포함)`` is the master ledger: it contains **all**
    collected items (Taewoong included) so the ``no`` runs continuously up to
    the newest document, in the canonical order that the detail selector and
    Excel export use.  2026년 이전 발표·상시 문서는 그 순서 뒤, 즉 대장 하단에
    모아 표시한다.
    """
    if tab == VIEW_GENERAL:
        return sort_ledger_for_display(data)
    return sort_ledger_for_display(item for item in data if view_tab_of(item) == tab)


def tab_label(tab):
    return TAB_LABELS.get(tab, tab)


def tab_counts(data):
    """Count each tab: Taewoong-only items, and the master ledger total.

    The 종합 tab is the whole ledger, so its count equals ``len(data)``.
    """
    counts = {VIEW_TAEWOONG: 0, VIEW_GENERAL: len(data)}
    for item in data:
        if view_tab_of(item) == VIEW_TAEWOONG:
            counts[VIEW_TAEWOONG] += 1
    return counts


def category_counts(items):
    counts = {}
    for item in items:
        key = doc_category_of(item)
        counts[key] = counts.get(key, 0) + 1
    return counts


def mdsap_status_is_stale(timestamp, now=None):
    from datetime import datetime, timezone, timedelta
    try:
        checked = datetime.fromisoformat(timestamp)
        if checked.utcoffset() is None:
            return True
        age = (now or datetime.now(timezone.utc)) - checked
        return age < timedelta(0) or age > timedelta(hours=48)
    except (ValueError, TypeError, OverflowError):
        return True


def mdsap_source_messages(state, rows, now=None):
    """Describe stored P0002 separately from the latest monitoring outcome."""
    numbers = [row.get('doc_no', '') for row in rows if isinstance(row, dict)
               and row.get('publisher') == 'MDSAP'
               and re.fullmatch(r'MDSAP AU P0002\.\d{3}', row.get('doc_no') or '')]
    stored = max(numbers) if numbers else '저장된 버전 없음'
    messages = [f'MDSAP AU P0002 마지막 저장 버전: {stored}',
                '[MDSAP AU P0002 공식 페이지](https://www.mdsap.global/documents/library/audit-approach)']
    state = state if isinstance(state, dict) else {}
    sources = state.get('sources')
    if 'sources' not in state:
        outcome = state.get('status')  # Legacy status has no per-source details.
    else:
        outcome = sources.get('p0002') if isinstance(sources, dict) else None
    if outcome != 'ok' or mdsap_status_is_stale(state.get('checked_at'), now):
        messages.append('MDSAP AU P0002 최신 여부 미확인 · 수동 확인 권장')
    return messages


def display_doc_no(item):
    """Suppress MHRA's synthetic event identifier, not real document numbers."""
    number = (item.get("doc_no") or "").replace("\n", " ")
    if item.get("publisher") == "MHRA (UK)" and re.fullmatch(r"MHRA-[0-9a-f]{24}", number):
        return ""
    return number


def permanent_update_workflow_url():
    """Return the authenticated GitHub UI for a durable manual update.

    The public Streamlit app must not carry a repository write token. GitHub's
    own workflow page performs authentication and exposes the existing
    ``workflow_dispatch`` action to authorized repository users.
    """
    return (
        "https://github.com/leejumping1-bit/regulatory-crawling/"
        "actions/workflows/scheduled_crawl.yml"
    )


def effective_month(item):
    """Return the stored month bucket, or UNKNOWN when it is unavailable."""
    return item.get("search_month") or "UNKNOWN"


# The ledger tracks notices published from 2026 on.  A document published
# before that (most MHRA pages were first published years ago) or one marked
# ``상시`` carries no publication date inside the ledger window, so it is not a
# month notice and must not answer a 조회월 search.
LEDGER_PUBLISH_START = "2026-01"
_PUBLISH_DATE_RE = re.compile(r"\d{4}-\d{2}(?:-\d{2})?")


def _valid_date_text(value):
    """Return a stored date as text only when it is a real YYYY-MM[-DD] date."""
    from datetime import date

    if not isinstance(value, str):
        return None
    value = value.strip()
    if not _PUBLISH_DATE_RE.fullmatch(value):
        return None
    try:
        date.fromisoformat(value if len(value) == 10 else value + "-01")
    except ValueError:
        return None
    return value


def is_standing_or_pre_2026(item):
    """True for ``상시`` documents and for notices published before 2026.

    Such a row has no 고시일 to show and is left out of every specific-month
    view; it is listed only under ``전체``, below the 2026+ notices.
    """
    if item.get("search_month") == "상시":
        return True
    published = _valid_date_text(item.get("publish_date"))
    if published is None:
        return True
    return published[:7] < LEDGER_PUBLISH_START


def ledger_publish_date(item):
    """Return the 고시일 cell: a 2026+ publication date, otherwise ``-``.

    A pre-2026 publication date is the page's first publication, not a notice
    inside the collection window, and ``상시`` is not a date at all.
    """
    if is_standing_or_pre_2026(item):
        return "-"
    return _valid_date_text(item.get("publish_date")) or "-"


def ledger_update_date(item):
    """Return the 개정·업데이트일 cell: change/revision date, else ``-``."""
    for key in ("change_date", "revision_date"):
        value = _valid_date_text(item.get(key))
        if value:
            return value
    return "-"


def sort_ledger_for_display(data):
    """Order a ledger view: newest notice on top, standing documents last.

    ``no`` 는 맨 아래가 1번이므로 2026년 이후 공고는 번호 내림차순(최신 먼저)
    으로 놓는다. 2026년 이전 발표·상시 문서는 그 아래에 모아, 그 안에서는
    개정·업데이트일이 최신인 문서가 먼저 오고 업데이트일이 없는 문서는
    ``no`` 가 큰(나중에 들어온) 문서부터 뒤에 붙는다.
    """
    items = list(data)
    notices = [item for item in items if not is_standing_or_pre_2026(item)]
    standing = [item for item in items if is_standing_or_pre_2026(item)]
    standing = sorted(standing,
                      key=lambda item: (ledger_update_date(item) != "-",
                                        ledger_update_date(item),
                                        display_no(item) or 0),
                      reverse=True)
    return sort_for_ledger(notices) + standing


def build_month_options(data):
    """Return the 조회월 options: ``전체`` plus the 2026+ notice months.

    ``상시`` and months before 2026 are never options because no row in those
    buckets answers a month search.
    """
    from datetime import date

    months = {effective_month(item) for item in data
              if not is_standing_or_pre_2026(item)}
    months = {month for month in months if isinstance(month, str)
              and _PUBLISH_DATE_RE.fullmatch(month)
              and month >= LEDGER_PUBLISH_START}
    options = ["전체"] + sorted(months, reverse=True)
    if len(options) == 1:
        options.append(date.today().strftime("%Y-%m"))
    return options


def filter_by_month(data, selected_month="전체"):
    """Return all data by default; a month excludes 상시/pre-2026 documents."""
    if not selected_month or selected_month == "전체":
        return list(data)
    return [item for item in data
            if not is_standing_or_pre_2026(item)
            and effective_month(item) == selected_month]


def effective_publisher(item):
    """Return the stored publisher, or UNKNOWN when it is unavailable."""
    return item.get("publisher") or "UNKNOWN"


def publisher_label(value):
    """Display label only; never change the stored publisher identity."""
    return "MDSAP AU" if value == "MDSAP" else value


def display_publisher(item):
    return publisher_label(item.get("publisher") or "-")


def filter_by_publisher(data, selected_publisher="전체"):
    """Return all data by default, filtering only when a publisher is selected."""
    if not selected_publisher or selected_publisher == "전체":
        return list(data)
    return [item for item in data if effective_publisher(item) == selected_publisher]

# 요약문 안에서 반복되는 상투적 안내 문구. 화면·엑셀에는 실제 핵심 내용을 보여주고,
# 이런 메타 문장은 "한줄 요약" 자리를 차지하지 않도록 걸러낸다.
SUMMARY_META_PATTERNS = (
    re.compile(r"아래 내용은 원문에서 .{0,60}?우선 추출한 결과입니다"),
    re.compile(r"원문에서 확인되는 .{0,60}?검토해야 합니다"),
    re.compile(r"본 요약은 자동 발췌이므로"),
    re.compile(r"규칙기반 fallback은"),
)
RULE_BASED_SUMMARY_MARKER = "[요약 한계] 규칙기반"
# 요약문에서 핵심을 보여줄 섹션의 우선순위.
# (규칙기반 발췌본은 [핵심 내용]이 안내 문구뿐이므로 다음 후보로 넘어간다.)
SUMMARY_SECTION_PRIORITY = (
    "핵심 내용",
    "최근 공식 변경",
    "원문 핵심 번역",
    "원문 핵심 발췌",
    "제조업체 의무사항",
    "주요 요구사항 또는 변경사항",
)
_SUMMARY_HEADING_RE = re.compile(r"(?m)^\s*\[([^\]\r\n]+)\]")

# 01 월별 업데이트 요약 보고서는 다른 직원도 보는 문서다. 영문 원문을 그대로 잘라
# 보여 주면 읽기 어려우므로, 요약 발췌에서는 한국어 문단만 사용한다.
_HANGUL_RE = re.compile(r"[가-힣]")
_LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
NO_KOREAN_SUMMARY_NOTICE = "한글 요약이 아직 없습니다. 03 탭에서 원문을 확인해 주세요."


def korean_ratio(text):
    """Return the Hangul share of the letters in ``text`` (0.0 ~ 1.0)."""
    text = str(text or "")
    hangul = len(_HANGUL_RE.findall(text))
    latin = len(_LATIN_LETTER_RE.findall(text))
    if hangul + latin == 0:
        return 0.0
    return hangul / (hangul + latin)


def is_korean_passage(text, threshold=0.25):
    """True when a summary passage is Korean, not copied English source text.

    숫자·날짜만 있는 짧은 조각(영문 글자가 없음)은 한국어 요약의 일부로 본다.
    """
    text = str(text or "").strip()
    if not text:
        return False
    if not _LATIN_LETTER_RE.search(text):
        return True
    return korean_ratio(text) >= threshold


def korean_excerpts(texts):
    """Keep only Korean passages; drop English source sentences."""
    return [text for text in texts if is_korean_passage(text)]


def is_meta_notice(text):
    """True for a boilerplate guidance line rather than an actual finding."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip(" \t-•*")
    if not clean:
        return False
    return any(pattern.search(clean) for pattern in SUMMARY_META_PATTERNS)


def strip_meta_notices(text):
    """Drop boilerplate notice lines, keeping the real sentences around them."""
    lines = [line for line in str(text or "").splitlines() if not is_meta_notice(line)]
    return "\n".join(lines).strip()


def summary_section(summary, name):
    """Return a ``[name]`` section body (heading not included), or None."""
    text = str(summary or "")
    headings = list(_SUMMARY_HEADING_RE.finditer(text))
    for index, heading in enumerate(headings):
        if not heading.group(1).startswith(name):
            continue
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        return text[heading.end():end]
    return None


def summary_kind(summary):
    """Classify a stored summary for display: ai / rule_based / plain / none."""
    text = str(summary or "").strip()
    if not text:
        return "none"
    if RULE_BASED_SUMMARY_MARKER in text or any(
            pattern.search(text) for pattern in SUMMARY_META_PATTERNS):
        return "rule_based"
    if "[문서 목적]" in text or "[적용 범위]" in text:
        return "ai"
    return "plain"


def extract_core_content(summary):
    """Return only the real ``[핵심 내용]`` of an auto-generated summary.

    Export files should not repeat the purpose/scope/caveat sections in the
    Manufacturer obligation cell.  When ``[핵심 내용]`` holds only the
    rule-based boilerplate notice ("아래 내용은 원문에서 ... 우선 추출한 결과입니다"),
    the actual core passages ([최근 공식 변경] / [원문 핵심 번역] / [원문 핵심 발췌]) are
    returned instead so the cell shows findings rather than a disclaimer.  영문 원문을
    그대로 붙인 발췌는 한국어 요약이 아니므로 건너뛰고 한국어 문단을 고른다.  If the
    summary has no structured marker at all, return an empty string.
    """
    text = str(summary or "").strip()
    if not text:
        return ""

    candidates = [summary_section(text, "핵심 내용")]
    for name in ("최근 공식 변경", "원문 핵심 번역", "원문 핵심 발췌", "제조업체 의무사항"):
        candidates.append(summary_section(text, name))
    if candidates[0] is None:
        return ""
    for candidate in candidates:
        if candidate is None:
            continue
        cleaned = strip_meta_notices(candidate)
        if cleaned and is_korean_passage(cleaned):
            return cleaned.strip(" \t\r\n:-")
    return ""


def estimate_export_row_height(values, column_widths):
    """Estimate a wrapped Excel row height for the export layout.

    XlsxWriter can wrap text but Excel does not reliably calculate row height
    for every generated workbook.  Estimate it here so long core-content cells
    are visible immediately instead of being hidden behind a one-line row.
    """
    max_lines = 1
    for value, width in zip(values, column_widths):
        text = str(value or "")
        if not text:
            continue
        chars_per_line = max(1, int(width * 1.6))
        lines = sum(max(1, (len(line) + chars_per_line - 1) // chars_per_line)
                    for line in text.splitlines())
        max_lines = max(max_lines, lines)
    return min(240, max(18, 6 + max_lines * 13))


def _section_passages(content, limit=2):
    """Split one section into at most ``limit`` complete verbatim passages."""
    content = content.strip()
    if not content:
        return []
    bullets = list(re.finditer(r"(?m)^[ \t]*[-•*][ \t]+", content))
    if bullets and not content[:bullets[0].start()].strip():
        passages = []
        for index in range(min(limit, len(bullets))):
            start = bullets[index].start()
            end = bullets[index + 1].start() if index + 1 < len(bullets) else len(content)
            passages.append(content[start:end].rstrip())
        return passages
    if len(content) > 240:
        ends = list(re.finditer(r"[.!?。！？](?=\s|$)", content))
        return [content[:ends[min(1, len(ends) - 1)].end()] if ends else content]
    return [content]


def monthly_summary_excerpts(summary):
    """Select complete verbatim Korean passages, never synthesize or truncate words.

    Prefer the sections that actually carry findings — ``[핵심 내용]`` when it
    has real content, then the latest official change note, then the translated
    or verbatim source excerpt — and skip the rule-based boilerplate notice
    ("아래 내용은 원문에서 ... 우선 추출한 결과입니다").  영문 원문 문장은 01 보고서
    요약내용으로 쓰지 않는다(한국어 발췌만 남김).  Keep at most two complete bullet
    blocks, or two sentences in long prose.  Otherwise keep short text intact or the
    first two complete sentences; if boundaries are unavailable, retain the whole text.
    """
    text = str(summary or "")
    if not text.strip():
        return [], False
    passages = []
    for name in SUMMARY_SECTION_PRIORITY:
        content = summary_section(text, name)
        if content is None:
            continue
        remaining = 2 - len(passages)
        if remaining <= 0:
            break
        cleaned = strip_meta_notices(content)
        if not cleaned:
            continue
        passages.extend(_section_passages(cleaned, limit=remaining))
    if not passages:
        clean = strip_meta_notices(text) or text.strip()
        if len(clean) <= 240:
            passages = [clean]
        else:
            ends = list(re.finditer(r"[.!?。！？](?=\s|$)", clean))
            passages = [clean[:ends[min(1, len(ends) - 1)].end()]] if ends else [clean]
    korean = korean_excerpts(passages)
    shortened = len(korean) != len(passages) or len(passages) != 1 or (
        bool(passages) and passages[0] != text.strip())
    return korean, bool(shortened) if korean else False


def summary_headline(summary):
    """Return one clean line for the ``한줄 요약`` cell, or an empty string."""
    passages, _ = monthly_summary_excerpts(summary)
    if not passages:
        return ""
    line = re.sub(r"\s+", " ", passages[0]).strip()
    # 발췌 불릿의 "- " 같은 기호는 한줄 요약에 필요 없다.
    return re.sub(r"^[-•*]+\s*", "", line).strip()


def monthly_report_date(item):
    """Select an MHRA date only when its actual precision confirms the bucket.

    2026년 이전 발표·상시 문서는 고시일 대신 개정·업데이트일을 쓴다.
    """
    from datetime import date

    publication = item.get("publish_date") or "-"
    if item.get("publisher") == "ANVISA (Brazil)" and item.get("anvisa_comparison"):
        detected = item["anvisa_comparison"].get("detected_at", "")[:10]
        try:
            date.fromisoformat(detected)
        except (ValueError, TypeError):
            return publication, " (감지일 미확인)"
        return detected, " (감지일)"
    if is_standing_or_pre_2026(item):
        return ledger_update_date(item), ""
    if item.get("publisher") not in {"MHRA", "MHRA (UK)"}:
        return publication, ""
    month = item.get("search_month")

    def matches(value):
        if not isinstance(value, str) or not isinstance(month, str):
            return False
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            return False
        if not re.fullmatch(r"\d{4}-\d{2}(?:-\d{2})?", value):
            return False
        try:
            date.fromisoformat(value if len(value) == 10 else value + "-01")
        except ValueError:
            return False
        return value[:7] == month

    for key in ("change_date", "revision_date"):
        value = item.get(key)
        if matches(value):
            return value, ""
    if matches(item.get("publish_date")):
        return publication, ""
    return publication, " (해당 월 일치 미확인)"


def monthly_report_html(items, selected_month, selected_publisher):
    """Render the same filtered ledger as an escaped compact report table."""
    from html import escape

    def e(value):
        return escape(str(value or ""), quote=True)

    parts = [f'<div class="monthly-report"><h2>월별 업데이트 요약 보고서</h2><p>조회 월: {e(selected_month)} · 발행처: {e(publisher_label(selected_publisher))} · 총 {len(items)}건<br>월 기준: 대장 분류 월(search_month), 기관별로 고시·변경·개정일 기준이 다를 수 있음. 전체는 모든 월을 포함합니다.</p><div class="monthly-footnote">MHRA는 해당 월의 업데이트일 우선 표시 · 2026년 이전 발표·상시 문서는 전체 조회에서만 개정·업데이트일로 표시</div><div class="monthly-table-container"><table class="monthly-table"><thead><tr><th>No.</th><th>고시일</th><th>발행처</th><th>제목</th><th>요약내용</th><th>Manufacturer obligation</th></tr></thead><tbody>']
    for item in items:
        excerpts, shortened = monthly_summary_excerpts(item.get("summary"))
        if excerpts:
            summary = '<br>'.join('<span class="monthly-excerpt">' + e(x).replace("\n", "<br>") + '</span>' for x in excerpts)
        elif str(item.get("summary") or "").strip():
            # 요약은 있는데 한국어 문단이 없으면 영문 원문을 노출하지 않고 안내한다.
            summary = f'<div class="monthly-note">{e(NO_KOREAN_SUMMARY_NOTICE)}</div>'
        else:
            summary = '요약 없음'
        if shortened and excerpts:
            summary += '<div class="monthly-note">발췌 · 전체 내용은 03 탭</div>'
        if item.get("summary_status") == "summary_unavailable":
            summary += '<div class="monthly-warning">⚠ 한글 요약을 생성하지 못했습니다. 원문 링크에서 확인해 주세요.</div>'
        if item.get("summary_retained_stale"):
            warning = "이번 원문의 한글 요약 생성이 실패하거나 미뤄져 이전 요약을 표시합니다. 현재 원문과 다를 수 있습니다." if item.get("summary_retained_stale_reason") == "generation_failed_or_deferred" else "원문 재조회에 실패해 이전에 저장한 요약을 표시합니다. 최신 여부는 확인되지 않았습니다."
            summary += f'<div class="monthly-warning">⚠ {warning}</div>'
        title = e(item.get("title") or "-")
        obligation = item.get("manufacturer_obligation", item.get("sop_required")) or "-"
        date, annotation = monthly_report_date(item)
        parts.append(f'<tr class="monthly-row"><td>{e(item["no"])}</td><td><span style="white-space:nowrap">{e(date)}</span>{e(annotation)}</td><td>{e(display_publisher(item))}</td><td>{title}</td><td>{summary}</td><td>{e(obligation)}</td></tr>')
    parts.append('</tbody></table></div></div>')
    return ''.join(parts)


def anvisa_status_messages(state, now=None):
    """Show only neutral freshness guidance for the English reference."""
    from datetime import datetime, timedelta, timezone
    messages = ['ANVISA RDC 751 영문 참고본만 확인합니다. 법령 개정 감시가 아닙니다.']
    try:
        checked = datetime.fromisoformat(state['checked_at'])
        age = (now or datetime.now(timezone.utc)) - checked
        if checked.utcoffset() is None or age < timedelta(0) or age > timedelta(hours=12) or state['status'] != 'ok':
            raise ValueError('not current')
    except (TypeError, KeyError, ValueError, OverflowError):
        messages.append('ANVISA 영문 참고본 최신 여부 미확인 · 수동 확인 권장')
    return messages
