"""TGA(호주) 수집기 — ARGMD 페이지 갱신일 확인.

www.tga.gov.au 는 응답이 매우 느리거나 읽기 타임아웃이 나는 경우가 잦다. 기존
수집기는 기본 15초 타임아웃으로 한 번만 시도해서, TGA 자료가 대장에서 통째로
빠지는 일이 있었다. 여기서는

1. HTTP/1.1 세션(keep-alive·재시도 어댑터)으로 넉넉한 타임아웃(연결 10초/읽기 60초)과
   재시도를 주고,
2. 그래도 TGA가 응답하지 않으면 r.jina.ai 리더(공개 프록시)로 같은 페이지의
   마크다운 본문을 받아 갱신일과 본문을 추출한다.

ARGMD는 날짜가 붙은 뉴스가 아니라 상시 지침 페이지이므로, 페이지가 밝히는
"Last updated"를 개정일로, Published Time을 최초 게시일로 저장한다.
"""
import os
import re
import sys
from datetime import date

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from collectors.http_utils import DEFAULT_HEADERS, FetchResult  # noqa: E402
from collectors.pipeline import build_item  # noqa: E402
from collectors.summarizer import summarize  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

ARGMD_URL = "https://www.tga.gov.au/products/medical-devices/overview/australian-regulatory-guidelines-medical-devices-argmd"
JINA_FALLBACK_URL = "https://r.jina.ai/" + ARGMD_URL
TIMEOUT = (10, 40)
MAX_BODY = 20_000

MONTHS = {m.lower(): i + 1 for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"])}
LAST_UPDATED_RE = re.compile(
    r"Last updated\s*(?:\n+\s*|\s*:?\s*)(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", re.IGNORECASE)
PUBLISHED_RE = re.compile(r"Published Time:\s*(\d{4}-\d{2}-\d{2})")
TITLE = "Australian Regulatory Guidelines for Medical Devices (ARGMD)"


def _session():
    session = requests.Session()
    session.headers.update(DEFAULT_HEADERS)
    session.headers["Connection"] = "close"  # HTTP/1.1 고정(HTTP/2 협상 회피)
    retry = Retry(total=1, connect=1, read=0, backoff_factor=1.5,
                  status_forcelist=(429, 500, 502, 503, 504), allowed_methods=("GET",))
    adapter = HTTPAdapter(max_retries=retry, pool_connections=1, pool_maxsize=1)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def _direct_fetch(url=ARGMD_URL):
    """Return (html, error). Requests/urllib3 speaks HTTP/1.1 for these hosts."""
    try:
        with _session() as session:
            response = session.get(url, timeout=TIMEOUT)
            response.raise_for_status()
            response.encoding = response.apparent_encoding or response.encoding
            return response.text, None
    except requests.RequestException as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _jina_fetch(url=JINA_FALLBACK_URL):
    try:
        response = requests.get(url, headers=DEFAULT_HEADERS, timeout=(10, 90))
        response.raise_for_status()
        text = response.text
        return text if isinstance(text, str) and text.strip() else None
    except requests.RequestException:
        return None


def _iso(day, month_name, year):
    month = MONTHS.get(str(month_name).lower())
    if not month:
        return None
    try:
        return f"{int(year):04d}-{month:02d}-{int(day):02d}"
    except ValueError:
        return None


def parse_last_updated(text):
    match = LAST_UPDATED_RE.search(str(text or ""))
    return _iso(match.group(1), match.group(2), match.group(3)) if match else None


def parse_published(text):
    match = PUBLISHED_RE.search(str(text or ""))
    return match.group(1) if match else None


def _html_body(html):
    if BeautifulSoup is None:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer"]):
        tag.decompose()
    main = soup.select_one("main") or soup.select_one("article") or soup.body or soup
    return re.sub(r"\s+", " ", main.get_text(" ", strip=True)).strip()[:MAX_BODY]


def _markdown_body(markdown):
    """r.jina.ai 마크다운에서 머리말·메가메뉴를 걷어내고 본문만 남긴다."""
    text = str(markdown or "")
    heading = text.find("# " + TITLE)
    if heading >= 0:
        text = text[heading + len("# " + TITLE):]
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)      # 이미지
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)   # 링크 → 텍스트
    text = re.sub(r"https?://\S+", " ", text)                # 남은 URL
    text = re.sub(r"(?i)listen\s*print\s*share", " ", text)
    text = re.sub(r"\(?(?:linkedin|twitter|facebook|email)\)?", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"(?im)^\s*on this page\s*:?\s*$", " ", text)
    text = text.replace("Loading...", " ")
    text = re.sub(r"[*#>]+", " ", text)
    # 본문 끝을 알리는 꼬리 영역부터는 버린다.
    for marker in ("Related content", "Was this page helpful", "In this section"):
        index = text.find(marker)
        if index > 100:
            text = text[:index]
    text = re.sub(r"\s+", " ", text).strip()
    for phrase in ("Listen Print Share", "Listen Print", "Print Share"):
        text = text.replace(phrase, " ")
    return re.sub(r"\s+", " ", text).strip()[:MAX_BODY]


def _build(text, published, updated):
    body = _html_body(text) if "<html" in str(text).lower()[:1000] else _markdown_body(text)
    item = build_item(
        agency_label="TGA (Australia)", title=TITLE, url=ARGMD_URL,
        pub_date=published, doc_no="ARGMD", prefetched_text=body or None,
    )
    if updated:
        item["change_date"] = updated
    item["search_month"] = (published or updated or "")[:7]
    item["collected_date"] = date.today().isoformat()
    if body and item.get("summary_status") == "source_extracted":
        item["summary_source"] = {"type": "official_document_excerpt",
                                  "url": ARGMD_URL, "text": body[:4000]}
    item["date_note"] = "TGA 페이지 표기 기준(Last updated / Published Time)"
    return item


def run(since_year=2026, since_month=1, today_only=False):
    html, direct_error = _direct_fetch()
    text, route = html, "direct"
    if not text:
        text, route = _jina_fetch(), "jina"
    if not text:
        return [], FetchResult(False, blocked=True,
                               error=f"TGA 접속 실패(직접 조회: {direct_error})")

    published = parse_published(text)
    updated = parse_last_updated(text)
    if today_only and (updated or published) != date.today().isoformat():
        return [], None

    item = _build(text, published, updated)
    item["collection_route"] = route
    # 본문에서 요약을 만들지 못한 경우를 표시해 두면 앱이 '원문 확인 필요'를 보여준다.
    if item.get("summary_status") != "source_extracted":
        item["summary"] = summarize(TITLE + " (TGA ARGMD)", updated or published or TITLE)
    return [item], None


if __name__ == "__main__":
    found, block = run()
    print(f"수집 {len(found)}건", "block" if block else "")
    for f in found:
        print(" -", f["title"], f.get("change_date"), f.get("publish_date"))
