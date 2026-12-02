"""
MFDS(식품의약품안전처) 자동 수집기 — v2 (제목검색 방식)

이전 버전 문제: 게시판 최신글을 무작정 훑어서 상세페이지를 일일이 방문 → 느림.
이번 버전: MFDS 게시판이 자체 제공하는 "제목 검색" 기능을 그대로 사용한다.
  예) https://www.mfds.go.kr/brd/m_203/list.do?srchTp=0&srchWord=의료기기
사용자가 화면에서 확인해준 대로, 이 검색은 서버가 직접 필터링해서 결과를 돌려주므로
우리가 최신글을 판단할 필요 없이 "의료기기" 또는 "약전" 이 제목에 포함된 글만 정확히 받는다.

또한 board m_207(제개정고시등)처럼 첨부파일(PDF/HWPX) 링크가 목록 화면에 이미 노출되는
게시판은 상세페이지를 방문하지 않고 목록에서 바로 첨부파일을 받아 처리한다 — 훨씬 빠르다.
목록에 첨부가 없는 게시판만 상세페이지(view.do)를 방문해서 첨부를 찾는다.

법 자체가 통째로 갱신되는 「의료기기법」/「의료기기법 시행규칙」/「의료기기법 시행령」은
Gap 분석이 특히 중요하므로 SOP(★)를 항상 강제로 켠다.

※ robots.txt 우회에 대한 안내는 이전과 동일 — 사용자가 비상업적 사내 QA 모니터링 목적임을
확인하고 명시적으로 요청하여 respect_robots=False로 접근한다. 서버 부담 최소화를 위해
요청 사이에 딜레이를 둔다.
"""
import html
import re
import sys
import os
import time
from urllib.parse import urlencode, urljoin, urlparse, unquote

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from collectors.http_utils import fetch, fetch_binary  # noqa: E402
from collectors.file_extract import extract_text  # noqa: E402
from collectors.summarizer import summarize, guess_scope, guess_manufacturer_obligation  # noqa: E402
from collectors.diff_engine import generate_gap  # noqa: E402
from collectors.store import load_previous_snapshot, save_snapshot  # noqa: E402
from collectors.mfds_revision import collect_revision_evidence  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

BOARDS = {
    "법/시행령/시행규칙": "https://www.mfds.go.kr/brd/m_203/list.do",
    "고시훈령예규(고시전문)": "https://www.mfds.go.kr/brd/m_211/list.do",
    "제개정고시등": "https://www.mfds.go.kr/brd/m_207/list.do",
}

BOARD_KEYWORDS = {
    "법/시행령/시행규칙": ["의료기기", "약전"],
    "고시훈령예규(고시전문)": ["의료기기", "약전"],
    "제개정고시등": ["의료기기", "약전"],
}

BOARD_QUERY_PARAMS = {
    "법/시행령/시행규칙": {"data_stts_gubun": "C1004"},
    "고시훈령예규(고시전문)": {},
    "제개정고시등": {},
}

# 제목에 이 키워드가 포함된 경우만 수집 대상으로 삼는다 (서버 검색 + 클라이언트 재확인 이중 체크)
TITLE_KEYWORDS = ["의료기기", "약전"]

# 의료기기 규제와 무관한 R&D 사업·훈령·행정 운영규정은 수집하지 않는다.
# (예: 「범부처첨단의료기기연구개발사업운영관리규정」 훈령 — 의료기기 제조·품질·심사와 무관)
NON_DEVICE_TITLE_PATTERNS = (
    r"연구개발사업",
    r"운영관리규정",
    r"성과평가",
    r"사업단",
    r"\bR&D\b",
)
_NON_DEVICE_TITLE_RE = re.compile("|".join(NON_DEVICE_TITLE_PATTERNS), re.IGNORECASE)

# MFDS 페이지 어디에나 딸려 오는 전역 내비게이션(푸터) 문구. 본문 추출 시 버린다.
SITE_NAV_LINES = {
    "법률 제·개정 현황", "해외 규정 개정 소식", "임상시험 규제정보",
    "법, 시행령, 시행규칙", "고시훈령예규", "제개정고시등", "입법/행정예고",
    "공무원지침서/민원인안내서", "식의약법령정보 모바일서비스", "자료실",
    "법률 제·개정 현황 해외 규정 개정 소식 임상시험 규제정보",
}


def is_non_device_title(title):
    """의료기기 제조·품질·허가와 무관한 R&D·행정 운영 문서인지 판정한다."""
    return bool(_NON_DEVICE_TITLE_RE.search(str(title or "")))


def _is_site_nav_line(line):
    text = re.sub(r"\s+", " ", str(line or "")).strip()
    if not text:
        return False
    if text in SITE_NAV_LINES:
        return True
    # 푸터 메뉴가 한 줄로 붙어 나오는 경우(공백 포함 80자 이내, 메뉴 문구 2개 이상)
    hits = sum(1 for label in ("법률 제·개정 현황", "해외 규정 개정 소식", "임상시험 규제정보")
               if label in text)
    return hits >= 2 and len(text) <= 80


def _clean_notice_text(text):
    """사이트 내비게이션 줄을 걷어낸 공고 본문 텍스트."""
    lines = []
    for raw in str(text or "").splitlines():
        line = re.sub(r"\s+", " ", raw).strip()
        if not line or _is_site_nav_line(line):
            continue
        lines.append(line)
    return "\n".join(lines)


NOTICE_HEADING_RE = re.compile(
    r"(?:^|\n)\s*(?:[1-3１-３]\s*[.．\u3001]\s*)?(개정\s*이유|제정\s*이유|주요\s*내용|주요\s*사항|의견\s*제출)",
    re.IGNORECASE,
)
EFFECTIVE_DATE_RE = re.compile(
    r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*부터\s*시행"
)
OPINION_DEADLINE_RE = re.compile(
    r"(20\d{2})\s*년\s*(\d{1,2})\s*월\s*(\d{1,2})\s*일\s*까지"
)


def _notice_sections(text):
    """행정예고·입법예고 본문을 1. 개정이유 / 2. 주요내용 / 3. 의견제출로 나눈다."""
    source = _clean_notice_text(text)
    if not source:
        return {}
    matches = list(NOTICE_HEADING_RE.finditer(source))
    if not matches:
        return {}
    sections = {}
    for index, match in enumerate(matches):
        label = re.sub(r"\s+", "", match.group(1))
        key = ("개정이유" if label in {"개정이유", "제정이유"} else
               "주요내용" if label in {"주요내용", "주요사항"} else "의견제출")
        end = matches[index + 1].start() if index + 1 < len(matches) else len(source)
        body = source[match.end():end].strip(" :-.\n")
        if body and key not in sections:
            sections[key] = body
    return sections


def _summarize_notice(title, text, publish_date=None):
    """공고 본문의 1~3항을 그대로 구조화한 요약(없으면 빈 문자열)."""
    sections = _notice_sections(text)
    if "개정이유" not in sections and "주요내용" not in sections:
        return ""
    parts = []
    reason = sections.get("개정이유", "")
    content = sections.get("주요내용", "")
    opinion = sections.get("의견제출", "")
    parts.append("[문서 목적]")
    parts.append(reason or "원문에서 확인되지 않음")
    parts.append("")
    parts.append("[핵심 내용]")
    if content:
        items = re.split(r"(?=\s*[가-힣]\s*[.．]\s*)", content)
        for item in [i.strip() for i in items if i.strip()]:
            parts.append("- " + item)
    else:
        parts.append("원문에서 확인되지 않음")
    parts.append("")
    parts.append("[의견제출]")
    if opinion:
        deadline = OPINION_DEADLINE_RE.search(opinion)
        if deadline:
            parts.append(f"의견제출 기한: {deadline.group(1)}-{int(deadline.group(2)):02d}-{int(deadline.group(3)):02d}")
        parts.append(opinion[:600])
    else:
        parts.append("원문에서 확인되지 않음")
    parts.append("")
    parts.append("[적용 범위]")
    parts.append("행정예고 단계 문서입니다. 확정 고시의 시행일·경과조치를 별도로 확인해야 합니다."
                 if ("예고" in str(title or "")) else "원문에서 확인되지 않음")
    parts.append("")
    parts.append("[Manufacturer obligation]")
    parts.append("원문에서 확인되지 않음")
    if publish_date:
        parts.append("")
        parts.append(f"[공고일] {publish_date}")
    return "\n".join(parts).strip()


def _extract_effective_date(text):
    """본문에 명시된 시행일만 추출한다(추정하지 않음)."""
    match = EFFECTIVE_DATE_RE.search(_clean_notice_text(text))
    if not match:
        return None
    return f"{match.group(1)}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"


def _document_status(title):
    """초안(입법·행정예고)과 확정 고시를 구분한다."""
    text = str(title or "")
    if "예고" in text or "(안)" in text or "제정고시(안)" in text:
        return "draft"
    return "final"

# 이 문서들은 "법 원문 자체"가 통째로 교체되는 문서라 Gap 분석 중요도가 특히 높다 → SOP 강제 ★
FULL_LAW_PATTERNS = ["의료기기법 시행규칙", "의료기기법 시행령", "「의료기기법」"]
AMENDMENT_PATTERNS = (
    "일부개정", "전부개정", "개정령", "개정고시", "개정안", "개정 공포",
    "개정내용", "개정 내용", "amended", "amendment", "revision",
)

DATE_RE = re.compile(r"(20\d{2})[.\-](\d{1,2})[.\-](\d{1,2})")
DOC_NO_RE = re.compile(r"(제\s*20\d{2}-\d+\s*호|총리령\s*제\d+호|대통령령\s*제\d+호|법률\s*제\d+호)")
ATTACHMENT_EXTS = (".pdf", ".hwpx", ".hwp")
ALLOWED_HOSTS = {"mfds.go.kr", "www.mfds.go.kr", "law.go.kr", "www.law.go.kr"}

POLITENESS_DELAY = 1.0
LIST_TIMEOUT = 10
DETAIL_TIMEOUT = 10
FILE_TIMEOUT = 15
TIME_BUDGET_SECONDS = 150


def _normalize_date(text):
    m = DATE_RE.search(text or "")
    if not m:
        return None
    y, mo, d = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}"


def _is_full_law(title):
    return any(p.replace("「", "").replace("」", "") in title for p in FULL_LAW_PATTERNS)


def _safe_url(base_url, href):
    """MFDS가 공식적으로 연결하는 HTTPS 상세/첨부 호스트만 허용한다."""
    candidate = urljoin(base_url, href or "")
    parsed = urlparse(candidate)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        return None
    return candidate


def _is_attachment_href(href):
    path = urlparse(href or "").path.lower()
    return path.endswith(ATTACHMENT_EXTS) or path.endswith("/down.do") or "/down.do/" in path


def _attachment_filenames(content):
    """MFDS download.do 응답의 실제 포맷을 바이트 시그니처로 추정한다."""
    if content.startswith(b"%PDF"):
        return ["attachment.pdf"]
    if content.startswith(b"PK\x03\x04"):
        return ["attachment.hwpx", "attachment.docx"]
    return ["attachment.hwp"]


def _visible_detail_text(html):
    """MFDS 상세 페이지에서 게시글 본문만 추출한다."""
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer"]):
        tag.decompose()
    content = soup.select_one(".bv_cont") or soup.select_one("main") or soup.body or soup
    return _clean_notice_text(content.get_text("\n", strip=True))


def _has_major_content(text):
    normalized = re.sub(r"\s+", "", text or "")
    return "주요내용" in normalized or "주요사항" in normalized


def _is_amendment_notice(title, text=""):
    haystack = f"{title or ''}\n{text or ''}".lower()
    return any(pattern.lower() in haystack for pattern in AMENDMENT_PATTERNS)


def _extract_amendment_sections(text):
    """MFDS 개정 공고에서 Gap에 표시할 변경 설명만 추출한다.

    과거 전문을 확보하지 못한 경우에도 현재 법령 전문 전체를 반복 표시하지
    않도록, 공고의 개정 이유·주요 내용·신구조문대비표 등 변경 관련 절만 남긴다.
    """
    source = re.sub(r"\s+", " ", text or "").strip()
    if not source:
        return ""
    labels = (
        "개정이유", "개정 이유", "주요내용", "주요 내용", "주요사항",
        "신구조문대비표", "신·구조문대비표", "신구조문 대비표", "개정문",
    )
    label_re = re.compile("|".join(re.escape(label) for label in labels), re.IGNORECASE)
    matches = list(label_re.finditer(source))
    sections = []
    for index, match in enumerate(matches):
        start = match.start()
        end = matches[index + 1].start() if index + 1 < len(matches) else min(len(source), start + 3500)
        section = source[start:end].strip(" :-")
        if section and section not in sections:
            sections.append(section)
    return "\n\n".join(sections[:4])


def _build_mfds_gap(prev_text, body_text, title, publish_date, source_url=""):
    """MFDS 개정본의 과거 이력 부재를 안전하게 표현한다."""
    current = body_text or ""
    if prev_text and current:
        return generate_gap(prev_text, current)
    if not _is_amendment_notice(title, current):
        if current:
            return generate_gap(None, current)
        return {
            "past_text": "비교 제외 (원문 미확보)",
            "present_text": "비교 제외 (원문 미확보)",
            "diff_html": '<div class="diff-omit">원문을 확보하지 못해 Gap 분석을 수행하지 않았습니다.</div>',
        }

    changed = _extract_amendment_sections(current)
    date_label = publish_date or "개정일자 미확인"
    source_line = f"\n\n공식 개정 공고: {source_url}" if source_url else ""
    present = f"개정일자: {date_label}\n\n{changed}{source_line}" if changed else (
        f"개정일자: {date_label}\n\n공식 개정 공고의 변경 내용을 확인하세요.{source_line}"
    )
    escaped = html.escape(present).replace("\n", "<br>")
    source_html = (
        f'<br><br><a href="{html.escape(source_url, quote=True)}" target="_blank">'
        "공식 MFDS 개정 공고 열기</a>"
        if source_url else ""
    )
    return {
        "past_text": "과거 이력 확인 실패",
        "present_text": present,
        "diff_html": (
            '<div class="diff-del">과거 이력 확인 실패</div>\n'
            f'<div class="diff-add">{escaped}{source_html}</div>'
        ),
    }


def _extract_major_content(text):
    """상세 페이지의 공식 <주요내용>에서 가·나·다 항목만 추출한다."""
    source = text or ""
    marker = re.search(r"<\s*주요내용\s*>|<\s*주요사항\s*>|주요내용|주요사항", source, re.IGNORECASE)
    if not marker:
        return ""

    section = source[marker.end():]
    # 다음 꺾쇠 제목이나 별도 안내 섹션부터는 주요내용으로 보지 않는다.
    section = re.split(r"<\s*(?:참고사항|첨부|붙임|문의|향후계획|담당부서)\s*>", section, maxsplit=1, flags=re.IGNORECASE)[0]
    section = re.sub(r"\s+", " ", section).strip()
    item_re = re.compile(
        r"([가-힣])\s*\.\s*(.+?)(?=\s+[가-힣]\s*\.\s+|\Z)",
        re.IGNORECASE,
    )
    items = []
    for match in item_re.finditer(section):
        content = re.sub(r"\s+", " ", match.group(2)).strip(" -")
        if content:
            items.append(f"{match.group(1)}. {content}")
    if not items:
        return ""
    return "[주요내용]\n" + "\n".join(f"- {item}" for item in items)


def _is_law_go_kr_url(url):
    return urlparse(url or "").hostname in {"law.go.kr", "www.law.go.kr"}


def _extract_law_reason_section(html):
    """법령정보센터 제정·개정이유에서 ◇ 개정이유 및 주요내용만 추출한다."""
    if BeautifulSoup is None:
        return ""
    soup = BeautifulSoup(html or "", "html.parser")
    body = soup.select_one("#rvsConBody") or soup.body or soup
    text = body.get_text("\n", strip=True)
    match = re.search(r"◇\s*개정이유\s*및\s*주요내용", text)
    if not match:
        return ""
    section = text[match.end():]
    section = re.split(r"(?:<법제처 제공>|◇|【)", section, maxsplit=1)[0]
    section = re.sub(r"\s+", " ", section).strip(" :-")
    return f"[개정이유 및 주요내용]\n{section}" if section else ""


def _fetch_law_reason(view_url):
    """law.go.kr의 동적 제정·개정이유 패널을 공식 endpoint로 조회한다."""
    res = fetch(view_url, respect_robots=False, politeness_delay=POLITENESS_DELAY,
                timeout=DETAIL_TIMEOUT, allowed_hosts=ALLOWED_HOSTS)
    if not res.ok or BeautifulSoup is None:
        return "", None, (res.error if not res.ok else "beautifulsoup4 미설치")

    soup = BeautifulSoup(res.text, "html.parser")
    iframe = soup.select_one("iframe#lawService[src]")
    if not iframe:
        return "", None, "법령정보센터 본문 프레임을 찾지 못함"
    frame_url = _safe_url(view_url, iframe.get("src"))
    if not frame_url:
        return "", None, "법령정보센터 본문 URL을 확인하지 못함"

    frame = fetch(frame_url, respect_robots=False, politeness_delay=POLITENESS_DELAY,
                  timeout=DETAIL_TIMEOUT, allowed_hosts=ALLOWED_HOSTS)
    if not frame.ok:
        return "", None, frame.error
    fsoup = BeautifulSoup(frame.text, "html.parser")
    values = {node.get("id"): node.get("value", "") for node in fsoup.select("input[id]")}
    path_match = re.search(r"\((\d{4,}),?(\d{8})\)", unquote(urlparse(view_url).path))
    params = {
        "lsiSeq": values.get("lsiSeq", ""),
        "lsId": values.get("lsId", ""),
        "efYd": values.get("efYd", ""),
        "ancYd": path_match.group(2) if path_match else values.get("ancYd", ""),
        "ancNo": path_match.group(1) if path_match else values.get("ancNo", ""),
        "lsRvsGubun": "Rsn",
    }
    endpoint = urljoin(frame_url, "/LSW/lsRvsDocInfoR.do")
    reason = fetch(f"{endpoint}?{urlencode(params)}", respect_robots=False,
                   politeness_delay=POLITENESS_DELAY, timeout=DETAIL_TIMEOUT,
                   allowed_hosts=ALLOWED_HOSTS)
    if not reason.ok:
        return "", None, reason.error
    section = _extract_law_reason_section(reason.text)
    if not section:
        return "", None, "개정이유 및 주요내용 영역을 찾지 못함"
    m_no = DOC_NO_RE.search(reason.text)
    return section, (m_no.group(1) if m_no else None), "OK (법령정보센터 제정·개정이유)"


def _extract_rows_from_html(html, board_name, board_url, keyword, since_year, since_month):
    soup = BeautifulSoup(html, "html.parser")
    all_links = soup.select('a[href*="view.do"], a.title[href]')
    rows = []
    seen_urls = set()
    for a in all_links:
        title = a.get_text(" ", strip=True)
        href = a.get("href")
        if not title or len(title) < 4 or not href:
            continue
        if not any(kw in title for kw in BOARD_KEYWORDS.get(board_name, [keyword])):
            continue
        if is_non_device_title(title):
            # R&D 사업·행정 운영 훈령은 의료기기 규제 자료가 아니다.
            continue

        view_url = _safe_url(board_url, href)
        if not view_url:
            continue
        if view_url in seen_urls:
            continue
        seen_urls.add(view_url)

        block = a.find_parent("li") or a.find_parent("tr") or a.find_parent("div") or a
        block_text = block.get_text(" ", strip=True)
        pub_date = _normalize_date(block_text)
        if pub_date:
            y, mo = int(pub_date[:4]), int(pub_date[5:7])
            if (y, mo) < (since_year, since_month):
                continue

        attachments = []
        for att_a in block.find_all("a", href=True):
            att_href = att_a.get("href")
            if not _is_attachment_href(att_href):
                continue
            att_url = _safe_url(board_url, att_href)
            if att_url:
                attachments.append(att_url)

        m_no = DOC_NO_RE.search(block_text)
        rows.append({
            "board": board_name,
            "title": title,
            "view_url": view_url,
            "pub_date": pub_date,
            "attachments": attachments,
            "doc_no": m_no.group(1) if m_no else None,
        })
    return rows


def _search_board(board_name, board_url, keyword, since_year, since_month):
    """MFDS 게시판의 제목검색 기능을 이용한다. 다른 파라미터(board_id 등)는 게시판마다
    다를 수 있어 최소 파라미터(srchTp, srchWord)만 사용한다 — 서버가 기본값을 채워주는
    것으로 가정한다(사용자가 확인해준 실제 URL 기준)."""
    query = {"srchTp": "0", "srchWord": keyword}
    query.update(BOARD_QUERY_PARAMS.get(board_name, {}))
    url = f"{board_url}?{urlencode(query)}"
    res = fetch(
        url,
        respect_robots=False,
        politeness_delay=POLITENESS_DELAY,
        timeout=LIST_TIMEOUT,
        allowed_hosts=ALLOWED_HOSTS,
    )
    if not res.ok:
        print(f"[mfds][DEBUG] '{board_name}'({keyword}) 요청 실패: {res.error}")
        return [], res
    if BeautifulSoup is None:
        raise RuntimeError("beautifulsoup4 미설치")

    soup = BeautifulSoup(res.text, "html.parser")
    all_view_links = soup.select('a[href*="view.do"], a.title[href]')
    print(f"[mfds][DEBUG] '{board_name}'({keyword}) 응답 {len(res.text)}자, "
          f"view.do 링크 {len(all_view_links)}개 발견")
    if all_view_links:
        sample_titles = [a.get_text(strip=True)[:30] for a in all_view_links[:3]]
        print(f"[mfds][DEBUG]   샘플 제목: {sample_titles}")

    rows = _extract_rows_from_html(
        res.text, board_name, board_url, keyword, since_year, since_month
    )
    return rows, None


def _fetch_attachment_text(urls):
    for u in urls:
        content = fetch_binary(u, respect_robots=False, politeness_delay=POLITENESS_DELAY, timeout=FILE_TIMEOUT)
        if not content:
            continue
        for filename in _attachment_filenames(content):
            text, status = extract_text(content, filename)
            if text:
                return text, f"OK (목록 첨부: {filename})"
    return "", "첨부 추출 실패 또는 없음"


def _fetch_detail_and_attachment(view_url):
    """목록에 첨부가 없을 때만 상세페이지를 방문한다."""
    res = fetch(
        view_url,
        respect_robots=False,
        politeness_delay=POLITENESS_DELAY,
        timeout=DETAIL_TIMEOUT,
        allowed_hosts=ALLOWED_HOSTS,
    )
    if not res.ok or BeautifulSoup is None:
        return "", None, (res.error if not res.ok else "beautifulsoup4 미설치")

    if _is_law_go_kr_url(view_url):
        return _fetch_law_reason(view_url)

    dsoup = BeautifulSoup(res.text, "html.parser")
    page_text = _visible_detail_text(res.text)
    # 문서번호는 본문 첫머리의 공고·고시 번호를 우선한다(본문이 인용하는 과거 번호와 구분).
    m_no = DOC_NO_RE.search(re.sub(r"\s+", " ", page_text)[:600])

    # 제개정고시등(m_207)은 본문에 식약처가 정리한 <주요내용>이 있으므로
    # 전문 PDF보다 사람이 읽기 쉬운 공식 요약 본문을 우선 사용한다.
    if _has_major_content(page_text) and "/m_207/" in view_url:
        major_content = _extract_major_content(page_text)
        if major_content:
            return major_content, (m_no.group(1) if m_no else None), "OK (본문 주요내용 항목)"

    # 행정예고·입법예고 공고문은 사이트 푸터가 아니라 "1. 개정이유 ~ 3. 의견제출" 본문을
    # 요약 근거로 쓴다.
    sections = _notice_sections(page_text)
    if "개정이유" in sections or "주요내용" in sections:
        return (_clean_notice_text(page_text), (m_no.group(1) if m_no else None),
                "OK (본문 공고문 1~3항)")

    for att in dsoup.find_all("a", href=True):
        href = att.get("href")
        if not _is_attachment_href(href):
            continue
        file_url = _safe_url(view_url, href)
        if not file_url:
            continue
        content = fetch_binary(
            file_url,
            respect_robots=False,
            politeness_delay=POLITENESS_DELAY,
            timeout=FILE_TIMEOUT,
            allowed_hosts=ALLOWED_HOSTS,
        )
        if content:
            for filename in _attachment_filenames(content):
                text, status = extract_text(content, filename)
                if text:
                    return text, (m_no.group(1) if m_no else None), f"OK (상세페이지 첨부: {filename})"

    return page_text, (m_no.group(1) if m_no else None), "OK (첨부 없음 — 본문 텍스트)"


def run(since_year=2026, since_month=1, today_only=False):
    start = time.time()
    if today_only:
        from datetime import date
        since_year, since_month = date.today().year, date.today().month

    all_rows = {}
    for board_name, board_url in BOARDS.items():
        if time.time() - start > TIME_BUDGET_SECONDS:
            print("[mfds] 시간 예산 초과 — 목록 검색 단계에서 중단")
            break
        for kw in BOARD_KEYWORDS.get(board_name, TITLE_KEYWORDS):
            rows, err = _search_board(board_name, board_url, kw, since_year, since_month)
            if err:
                print(f"[mfds] '{board_name}'({kw}) 검색 실패: {err.error}")
                continue
            for r in rows:
                all_rows[r["view_url"]] = r  # URL 기준 중복 제거

    if today_only:
        from datetime import date
        today_str = date.today().isoformat()
        all_rows = {k: v for k, v in all_rows.items() if v.get("pub_date") == today_str}

    results = []
    for c in all_rows.values():
        if time.time() - start > TIME_BUDGET_SECONDS:
            print(f"[mfds] 시간 예산 초과 — 남은 {len(all_rows) - len(results)}건 건너뜀")
            break
        try:
            # m_207은 PDF보다 상세 페이지의 공식 <주요내용>(가·나·다)을 우선한다.
            if c["board"] == "제개정고시등":
                body_text, doc_no_from_detail, status = _fetch_detail_and_attachment(c["view_url"])
                doc_no = c["doc_no"] or doc_no_from_detail
            elif c["attachments"] and "예고" not in c["title"]:
                body_text, status = _fetch_attachment_text(c["attachments"])
                doc_no = c["doc_no"]
            else:
                body_text, doc_no_from_detail, status = _fetch_detail_and_attachment(c["view_url"])
                doc_no = c["doc_no"] or doc_no_from_detail

            doc_no = doc_no or c["board"]
            prev = load_previous_snapshot("MFDS", doc_no)
            gap = _build_mfds_gap(prev, body_text, c["title"], c["pub_date"], c["view_url"])
            if body_text:
                save_snapshot("MFDS", doc_no, body_text)

            summary_source = body_text
            full_law = _is_full_law(c["title"])
            notice_summary = _summarize_notice(c["title"], body_text, c["pub_date"]) if body_text else ""
            if body_text and notice_summary:
                summary = notice_summary
                summary_status = "source_extracted"
                import hashlib
                excerpt = _clean_notice_text(body_text)[:4000]
                summary_source_record = {
                    "type": "official_document_excerpt",
                    "text": excerpt,
                    "url": c["view_url"],
                    "sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                }
            elif body_text:
                summary = summarize(c["title"], summary_source)
                summary_status = "source_extracted"
                import hashlib
                excerpt = _clean_notice_text(body_text)[:4000]
                summary_source_record = {
                    "type": "official_document_excerpt",
                    "text": excerpt,
                    "url": c["view_url"],
                    "sha256": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                }
            else:
                summary = f"[요약 오류] 공식 원문을 확보·추출하지 못해 요약을 생성하지 않았습니다. ({status})"
                summary_status = "source_unavailable"
                summary_source_record = None

            item = {
                "search_month": (c["pub_date"] or "")[:7],
                "publish_date": c["pub_date"],
                "effective_date": _extract_effective_date(body_text) if body_text else None,
                "document_status": _document_status(c["title"]),
                "publisher": "MFDS (Korea)",
                "doc_no": doc_no,
                "title": c["title"],
                "summary": summary + (
                    "\n\n⚠ 법 원문 전체가 교체되는 문서입니다 — 아래 Gap 분석을 반드시 확인하세요."
                    if full_law else ""
                ),
                "summary_status": summary_status,
                "scope": guess_scope(c["title"] + " " + summary_source, title=c["title"], publisher="MFDS (Korea)"),
                "manufacturer_obligation": "★" if guess_manufacturer_obligation(c["title"], summary_source) else "",
                "url": c["view_url"],
                "revision_evidence": collect_revision_evidence({"url": c["view_url"], "title": c["title"]}),
                "gap_analysis": gap,
            }
            if summary_source_record:
                item["summary_source"] = summary_source_record
            results.append(item)
        except Exception as e:
            print(f"[mfds] 후보 처리 중 오류(건너뜀): {c.get('title')} — {e}")
            continue

    return results, None


if __name__ == "__main__":
    found, block = run(today_only=True)
    print(f"오늘자 수집 {len(found)}건")
    for f in found:
        print(" -", f["title"], f["url"])
