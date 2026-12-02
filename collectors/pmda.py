"""PMDA(일본) 수집기 — 영문 의료기기 QMS·규제 문서.

PMDA 영문 "Revision of Japanese Medical Device QMS requirements" 페이지는 뉴스 피드가
아니라 상시 참고문서 모음이다. 링크 제목에 개정 연도가 없는 PDF(예: 재제조 일회용
의료기기 기준)나 ISO 13485 대비표처럼 제목의 연도가 규격 연도(ISO 13485:2016)인
문서를 연도 필터로 버리면, 정작 심사에 필요한 핵심 QMS 문서가 통째로 사라진다.

그래서 수집 규칙은 다음과 같다.

* 같은 문서의 여러 개정판(예: 2014년판·2021년판)이 있으면 최신 개정판만 남긴다.
* 제목에 발행 연도가 없는 문서는 "오래된 문서"가 아니라 상시 참고문서로 보고 수집한다.
* 각 PDF 원문을 직접 내려받아 텍스트를 추출한 뒤 요약한다(상세 HTML 재조회 없음).
"""
import sys
import os
import re
from datetime import date
from urllib.parse import urljoin, urlparse

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from collectors.http_utils import fetch, fetch_binary  # noqa: E402
from collectors.file_extract import extract_text  # noqa: E402
from collectors.pipeline import build_item  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

PMDA_URL = "https://www.pmda.go.jp/english/review-services/regulatory-info/0004.html"
ALLOWED_HOSTS = {"pmda.go.jp", "www.pmda.go.jp"}
YEAR_RE = re.compile(r"\b(20\d{2})\b")
EVERGREEN_MONTH = "상시"
MAX_PDF_TEXT = 40_000


def _extract_year(title):
    years = [int(value) for value in YEAR_RE.findall(title or "")]
    return max(years) if years else None


def _is_in_scope(title, since_year):
    """Legacy helper kept for callers: is an explicit year at/after the start year?"""
    year = _extract_year(title)
    return year is not None and year >= since_year


def _revision_year(title):
    """연도가 있으면 그 중 가장 최근 연도, 없으면 None(상시 참고문서)."""
    return _extract_year(title)


def _family_key(title):
    """같은 문서의 다른 개정판을 묶기 위한 키(연도 제거)."""
    text = re.sub(r"(?:19|20)\d{2}", "", str(title or "")).lower()
    text = re.sub(r"[\s:,\-–]+", " ", text)
    return text.strip()


def _doc_no(title, url):
    """사람이 읽기 좋은 문서 번호. 같은 계열 문서끼리 겹치지 않게 연도를 남긴다."""
    text = re.sub(r"\s+", " ", str(title or "")).strip()
    year = _extract_year(text)
    suffix = f"({year})" if year else ""
    chapter = re.search(r"MO169\s*Chapter\s*([0-9]+(?:-[0-9]+)?)", text, re.IGNORECASE)
    if chapter and re.search(r"comparison table", text, re.IGNORECASE):
        return f"MHLW MO169 Ch.{chapter.group(1)} ISO 13485 대비표{suffix}"
    if chapter:
        return f"MHLW MO169 Ch.{chapter.group(1)} 영문번역{suffix}"
    if re.search(r"\bMO1\b", text):
        return "MHLW MO1 영문번역"
    if re.search(r"re-?manufactured", text, re.IGNORECASE):
        return "PMDA 재제조 일회용 의료기기 기준"
    return text[:70] or urlparse(url).path.rsplit("/", 1)[-1].removesuffix(".pdf")


def _safe_pdf_url(href):
    url = urljoin(PMDA_URL, href or "")
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_HOSTS:
        return None
    if not parsed.path.lower().endswith(".pdf"):
        return None
    return url


def select_documents(links):
    """Return the latest revision per document family from (title, url) links."""
    families = {}
    for title, url in links:
        if not title or len(title) < 6 or not url:
            continue
        year = _revision_year(title)
        key = _family_key(title)
        current = families.get(key)
        # 연도가 있는 문서가 연도 없는 문서를 대체하고, 둘 다 있으면 최신 연도를 남긴다.
        if current is None or (year or 0) > (current[0] or 0):
            families[key] = (year, title, url)
    return [(title, url, year) for year, title, url in families.values()]


def _pdf_text(url):
    content = fetch_binary(url, timeout=40, allowed_hosts=ALLOWED_HOSTS)
    if not content:
        return ""
    text, _status = extract_text(content, url.rsplit("/", 1)[-1])
    return (text or "").strip()[:MAX_PDF_TEXT]


def run(since_year=2026, since_month=1, today_only=False, max_items=20):
    if BeautifulSoup is None:
        raise RuntimeError("beautifulsoup4 미설치")

    res = fetch(PMDA_URL, timeout=25, retries=2)
    if res.robots_disallowed:
        return [], res
    if not res.ok:
        return [], res

    soup = BeautifulSoup(res.text, "html.parser")
    links = []
    for a in soup.select('a[href$=".pdf"]'):
        title = a.get_text(" ", strip=True)
        url = _safe_pdf_url(a.get("href"))
        if url:
            links.append((title, url))

    results = []
    for title, url, year in select_documents(links):
        if today_only:
            # 상시 참고문서 페이지는 "오늘 게시" 개념이 없다. 오늘자 모드에서는 수집하지 않는다.
            continue
        body_text = _pdf_text(url)
        item = build_item(
            agency_label="PMDA (Japan)",
            title=title, url=url, pub_date=None, doc_no=_doc_no(title, url),
            prefetched_text=body_text or None,
        )
        item["search_month"] = EVERGREEN_MONTH
        item["collected_date"] = date.today().isoformat()
        # 이 페이지는 발행일 피드가 아니라 현행 영문 참고문서 목록이다. 개정 연도는
        # 제목에 적힌 참고값으로만 남기고, 발행일·시행일로 단정하지 않는다.
        item["date_note"] = (
            f"상시 참고문서 — 제목 기재 개정 연도 {year} (발행일 아님)" if year is not None
            else "PDF 링크에 발행일·개정 연도 표기 없음 — 상시 참고문서"
        )
        if year is not None:
            item["revision_year"] = year
        if body_text and item.get("summary_status") == "source_extracted":
            item["summary_source"] = {"type": "official_document_excerpt",
                                      "url": url, "text": body_text[:4000]}
        results.append(item)
        if len(results) >= max_items:
            break
    return results, None


if __name__ == "__main__":
    found, block = run()
    print(f"수집 {len(found)}건")
    for f in found:
        print(" -", f["title"], f["url"])
