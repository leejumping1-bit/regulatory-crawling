"""
MDCG(EU) 수집기 — v3

두 개의 소스를 구분해서 처리한다 (2026-12-02 재검증 완료):

A) 의료기기 전용 피드 — 키워드 필터 없이 전부 수집
   https://health.ec.europa.eu/medical-devices-sector/latest-updates_en?page=N
   (한 페이지 20건, 페이지네이션 정상 동작. 이전에 쓰던
    /medical-devices-new-regulations/latest-updates_en 은 하위 주제만 보여 주고
    MDCG 2026-7(2026-11-26)·MDCG 2020-16 rev.5(2026-09-09) 같은 최신 문서가
    빠져 있었다. sector 피드에는 두 문서가 모두 첫 페이지에 있다.)

B) 그 외 페이지(EU 보건 전체 소식) — 1차로 제목의 의료기기 관련성을 검토해 수집
   https://health.ec.europa.eu/latest-updates_en?page=N (페이지당 10건)
   + https://health.ec.europa.eu/node/2/rss_en (최신 30건, 페이지네이션 보완)
   본문을 확보한 경우 2차로 본문에 명시적 의료기기 용어(device_scope)가 있는지 확인한다.

파싱 방식: 이전 버전은 특정 URL 패턴(/latest-updates/...-YYYY-MM-DD_en)에만 의존해서
eur-lex.europa.eu, ec.europa.eu/newsroom 등 다른 도메인으로 연결되는 항목을 놓쳤다.
이번에는 "News announcement" 라는 이 사이트가 각 항목마다 항상 표시하는 라벨 문자열을
기준으로 원문 HTML을 조각내고, 각 조각 안에서 날짜와 (텍스트가 있는) 첫 링크를 뽑는
방식으로 바꿔 도메인에 상관없이 항목을 잡아낸다.
"""
import re
import sys
import os
import xml.etree.ElementTree as ET
from datetime import date
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse, parse_qs, urljoin

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from collectors.http_utils import fetch, fetch_binary  # noqa: E402
from collectors.device_scope import has_explicit_device_term  # noqa: E402
from collectors.file_extract import extract_text  # noqa: E402
from collectors.summarizer import summarize, guess_scope, guess_manufacturer_obligation  # noqa: E402
from collectors.diff_engine import generate_document_gap  # noqa: E402
from collectors.store import load_previous_snapshot, save_snapshot, load_regulations  # noqa: E402
from collectors.mdcg_revision import backfill_items  # noqa: E402

try:
    from bs4 import BeautifulSoup
except ImportError:
    BeautifulSoup = None

BASE = "https://health.ec.europa.eu"
SCOPED_URL_TMPL = BASE + "/medical-devices-sector/latest-updates_en?page={page}"
GENERAL_URL_TMPL = BASE + "/latest-updates_en?page={page}"
GENERAL_RSS_URL = BASE + "/node/2/rss_en"
# 의료기기 섹션 전용 RSS — 페이지 페이지네이션이 page=1 이후 같은 목록을 돌려주지만
# 이 피드는 최신 30건(2025-12까지)을 한 번에 제공한다.
SCOPED_RSS_URL = BASE + "/node/12916/rss_en"
ENDORSED_URL = BASE + "/medical-devices-sector/new-regulations/guidance-mdcg-endorsed-documents-and-other-guidance_en"

SPLIT_MARKER = "News announcement"
DATE_RE = re.compile(r"(\d{1,2}\s+[A-Za-z]+\s+20\d{2})")
ANCHOR_RE = re.compile(r'<a[^>]+href="(?P<url>[^"]+)"[^>]*>(?P<title>[^<]{6,300})</a>')
# 상세 페이지의 첨부 링크는 절대 URL일 때도 있고("/document/download/...") 상대
# URL일 때도 있다. MDCG 2026-7 페이지가 상대 경로만 제공해 PDF를 놓쳤다.
DOWNLOAD_RE = re.compile(r'href="(?P<url>[^"]*/document/download/[^"]+)"')

MONTHS = {m: i + 1 for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June",
     "July", "August", "September", "October", "November", "December"])}

# 1차 의료기기 관련성 판정 — 원시 부분문자열(" mdr", "udi") 대신 단어 경계를 쓴다.
# "informative", "studio" 같은 단어에 걸리지 않으면서 IVDR/PSUR/PMS/UDI-DI 같은
# 의료기기 규제 용어를 놓치지 않도록 한 목록이다.
DEVICE_SIGNAL_RE = re.compile(
    r"medical[\s-]+devices?"
    r"|in[\s-]+vitro[\s-]+diagnostics?"
    r"|\bivds?\b"
    r"|\bivdr\b"
    r"|\bmdr\b"
    r"|\bmdcg\b"
    r"|\beudamed\b"
    r"|\bemdn\b"
    r"|\budi(?:-di)?\b"
    r"|\bpsur\b"
    r"|\bpms\b"
    r"|post-market"
    r"|\bvigilance\b"
    r"|notified\s+bod(?:y|ies)"
    r"|\bimplant"
    r"|harmonised\s+standards?",
    re.IGNORECASE,
)
# 의료기기 용어가 하나도 없는데 이런 단어만 있으면 비(非)의료기기 소식이다.
NON_DEVICE_SIGNAL_RE = re.compile(
    r"\bmedicines?\b|\bcosmetics?\b|\bSCCS\b|\bbloods?\b|\btissues?\b",
    re.IGNORECASE,
)
# 제외어가 있어도 아래 용어가 제목에 함께 있으면 의료기기 문서로 본다.
EXPLICIT_DEVICE_SIGNAL_RE = re.compile(
    r"medical[\s-]+devices?"
    r"|in[\s-]+vitro"
    r"|\bivds?\b"
    r"|\bivdr\b"
    r"|\bmdr\b"
    r"|\bmdcg\b"
    r"|\beudamed\b"
    r"|\bemdn\b"
    r"|\budi(?:-di)?\b"
    r"|notified\s+bod(?:y|ies)",
    re.IGNORECASE,
)

# 웨비나·기록영상 안내는 규제 문서가 아니므로 EU/eNews 수집에서 제외한다.
WEBINAR_EXCLUDE_RE = re.compile(r"\bwebinars?\b|웨비나", re.IGNORECASE)

MAX_PAGES_FULL = 15
MAX_PAGES_TODAY = 2
CHUNK_WINDOW = 3000  # 한 항목의 컨텍스트로 볼 최대 글자 수 (다음 항목까지 침범 방지)
# 첨부 PDF가 없는 상세 페이지에서 본문으로 인정할 최소 글자 수(내비게이션 잡음 제거)
WEB_BODY_MIN_CHARS = 200

# 링크 텍스트가 이런 것들이면 항목 제목이 아니라 사이트 내비게이션/언어선택 등이다
EXCLUDE_TITLE_SUBSTR = ["Skip to", "RSS", "Show", "Read more", "Next", "Previous"]


def _is_excluded_topic(title: str) -> bool:
    """웨비나·기록영상 홍보처럼 규제 문서가 아닌 항목을 거른다(#9 같은 항목)."""
    return bool(WEBINAR_EXCLUDE_RE.search(title or ""))


def _is_md_related(title: str) -> bool:
    """1차 판정: 제목에 의료기기 규제 용어가 있는지, 비의료기기 소식은 아닌지."""
    value = title or ""
    if not DEVICE_SIGNAL_RE.search(value):
        return False
    if NON_DEVICE_SIGNAL_RE.search(value) and not EXPLICIT_DEVICE_SIGNAL_RE.search(value):
        return False
    return True


def _parse_date_text(text):
    m = DATE_RE.search(text)
    if not m:
        return None
    parts = m.group(1).split()
    if len(parts) != 3:
        return None
    d, mon, y = parts
    mo = MONTHS.get(mon)
    if not mo:
        return None
    try:
        return f"{y}-{mo:02d}-{int(d):02d}"
    except ValueError:
        return None


def _extract_items(html):
    """SPLIT_MARKER 기준으로 조각을 내고, 각 조각에서 날짜 + 첫 제목링크를 뽑는다."""
    chunks = html.split(SPLIT_MARKER)[1:]  # 첫 조각은 마커 이전(헤더 영역)이라 제외
    items = []
    for chunk in chunks:
        window = chunk[:CHUNK_WINDOW]
        pub_date = _parse_date_text(window)
        if not pub_date:
            continue

        found_title = None
        found_url = None
        for m in ANCHOR_RE.finditer(window):
            title = m.group("title").strip()
            url = m.group("url")
            if any(x in title for x in EXCLUDE_TITLE_SUBSTR):
                continue
            if url.startswith("#") or url.startswith("/latest-updates_") or "_bg" == url[-3:]:
                continue
            found_title, found_url = title, url
            break

        if not found_title:
            continue

        full_url = found_url if found_url.startswith("http") else BASE + found_url
        items.append({"title": found_title, "url": full_url, "pub_date": pub_date})
    return items


def _extract_endorsed_items(html, since_year, since_month):
    """공식 MDCG endorsed-documents 표에서 번호 문서와 첨부 행을 추출한다."""
    if BeautifulSoup is None:
        return []
    soup = BeautifulSoup(html or "", "html.parser")
    items = []
    for row in soup.find_all("tr"):
        cells = row.find_all("td")
        if len(cells) < 3:
            continue
        reference = cells[0].get_text(" ", strip=True)
        if not re.match(r"^MDCG\s+\d{4}-\d+", reference, re.IGNORECASE):
            continue
        publication = cells[2].get_text(" ", strip=True)
        match = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})", publication, re.IGNORECASE)
        if not match:
            continue
        month = MONTHS[match.group(1).capitalize()]
        year = int(match.group(2))
        if (year, month) < (since_year, since_month):
            continue
        link = cells[0].find("a", href=True)
        if not link:
            continue
        anchor = re.sub(r"[^a-z0-9]+", "-", reference.lower()).strip("-")
        body_title = cells[1].get_text(" ", strip=True)
        is_revision = bool(re.search(r"\brev\.?\s*\d+\b|revision|revised", reference, re.IGNORECASE))
        if not is_revision:
            body_title = re.sub(r"^Position Paper:\s*", "", body_title, flags=re.IGNORECASE)
        # "Position Paper:"를 임의로 앞에 붙이면 표의 Title 셀과 달라져 첨부파일
        # 매칭이 실패하고, 뉴스 피드 제목과도 중복 항목으로 갈라졌다.
        title = f"{reference}: {body_title}" if is_revision else f"New {reference}: {body_title}"
        item = {
            "title": title,
            "url": f"{ENDORSED_URL}#{anchor}",
            # The endorsed table exposes only "July 2026", not a day.
            # Never invent the first day of the month.
            "pub_date": f"{year:04d}-{month:02d}",
            "source": "endorsed",
        }
        # 카탈로그 행의 PDF 링크는 상세 페이지에 첨부가 없을 때 대체 경로로 쓰인다.
        if "/document/download/" in (link.get("href") or ""):
            item["attachment_url"] = urljoin(ENDORSED_URL, link["href"])
        items.append(item)
    return items


def _crawl_endorsed_index(since_year, since_month):
    """최신 소식 피드에 없는 MDCG 번호 문서도 공식 목록에서 보완한다."""
    res = fetch(ENDORSED_URL, respect_robots=False)
    if not res.ok:
        print(f"[mdcg][DEBUG] endorsed 문서 목록 요청 실패: {res.error}")
        return []
    items = _extract_endorsed_items(res.text, since_year, since_month)
    print(f"[mdcg][DEBUG] endorsed 문서 목록에서 {len(items)}건 보완")
    return items


def _parse_rss_date(value):
    try:
        return parsedate_to_datetime(value).date().isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _crawl_rss(rss_url, since_year, since_month, today_only=False, require_keyword=False, source="scoped"):
    """RSS 최신 목록으로 페이지네이션을 보완한다.

    섹션 페이지는 최근 20건까지만 안정적으로 보여 주고, 일반 피드는 페이지당 10건이다.
    RSS는 최신 30건을 한 번에 주므로 그 구간을 빠뜨리지 않는다.
    """
    res = fetch(rss_url, respect_robots=False)
    if not res.ok:
        print(f"[mdcg][DEBUG] RSS 요청 실패({rss_url}): {res.error}")
        return []
    try:
        root = ET.fromstring(res.text or "")
    except ET.ParseError:
        print(f"[mdcg][DEBUG] RSS XML 파싱 실패({rss_url})")
        return []

    today_str = date.today().isoformat()
    items = []
    for node in root.iter("item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        pub_date = _parse_rss_date(node.findtext("pubDate"))
        if not title or not link.startswith("https://") or not pub_date:
            continue
        if today_only:
            if pub_date != today_str:
                continue
        elif (int(pub_date[:4]), int(pub_date[5:7])) < (since_year, since_month):
            continue
        if _is_excluded_topic(title):
            continue
        if require_keyword and not _is_md_related(title):
            continue
        items.append({"title": title, "url": link, "pub_date": pub_date, "source": source})
    print(f"[mdcg][DEBUG] RSS({source})에서 {len(items)}건 보완")
    return items


def _crawl_feed(url_tmpl, since_year, since_month, today_only, require_keyword,
                source="scoped", rss_url=None):
    today_str = date.today().isoformat()
    max_pages = MAX_PAGES_TODAY if today_only else MAX_PAGES_FULL

    candidates = []
    previous_page_urls = None
    for page in range(max_pages):
        # health.ec.europa.eu의 robots.txt는 이 경로들을 명시적으로 허용하는 것을 직접
        # 확인했다(Drupal 표준 템플릿 - /admin/, /core/ 등만 차단). respect_robots=False는
        # 정책을 무시하는 게 아니라, robots.txt 조회 자체가 방화벽/리다이렉트 등으로
        # 흔들려 오탐(false positive) 차단이 나는 것을 막기 위한 안전장치다.
        res = fetch(url_tmpl.format(page=page), respect_robots=False)
        if res.robots_disallowed:
            return [], res
        if not res.ok:
            print(f"[mdcg][DEBUG] page={page} 요청 실패: {res.error}")
            break

        marker_count = res.text.count(SPLIT_MARKER)
        print(f"[mdcg][DEBUG] page={page} 응답 {len(res.text)}자, "
              f"'{SPLIT_MARKER}' 문자열 {marker_count}회 발견")

        items = _extract_items(res.text)
        page_urls = frozenset(it["url"] for it in items)
        if page and page_urls and page_urls == previous_page_urls:
            print(f"[mdcg][DEBUG] page={page}가 이전 페이지와 동일 — "
                  "페이지네이션 미동작으로 판단하고 중단(RSS가 보완)")
            break
        previous_page_urls = page_urls
        print(f"[mdcg][DEBUG] page={page} 파싱된 항목 {len(items)}개")
        if not items:
            if marker_count > 0:
                print(f"[mdcg][DEBUG]   ⚠ 마커는 있는데 항목 추출 실패 — 정규식(ANCHOR_RE/DATE_RE) 불일치 의심")
            else:
                print(f"[mdcg][DEBUG]   ⚠ 마커 자체가 없음 — 자바스크립트 렌더링(빈 뼈대 HTML) 의심")
            break

        stop = False
        for it in items:
            if today_only:
                if it["pub_date"] != today_str:
                    stop = True
                    continue
            else:
                y, mo = int(it["pub_date"][:4]), int(it["pub_date"][5:7])
                if (y, mo) < (since_year, since_month):
                    stop = True
                    continue

            if require_keyword and not _is_md_related(it["title"]):
                continue
            if _is_excluded_topic(it["title"]):
                continue

            candidates.append(dict(it, source=source))

        if stop:
            break

    if rss_url:
        candidates.extend(_crawl_rss(rss_url, since_year, since_month, today_only,
                                     require_keyword=require_keyword, source=source))

    seen = set()
    unique = []
    for c in candidates:
        if c["url"] in seen:
            continue
        seen.add(c["url"])
        unique.append(c)
    return unique, None


def run(since_year=2026, since_month=1, today_only=False):
    scoped, err1 = _crawl_feed(SCOPED_URL_TMPL, since_year, since_month, today_only,
                               require_keyword=False, source="scoped", rss_url=SCOPED_RSS_URL)
    if err1:
        return [], err1
    general, err2 = _crawl_feed(GENERAL_URL_TMPL, since_year, since_month, today_only,
                                require_keyword=True, source="general", rss_url=GENERAL_RSS_URL)
    if err2:
        # 일반 피드가 막혀도 전용 피드 결과는 살린다
        general = []

    endorsed = [] if today_only else _crawl_endorsed_index(since_year, since_month)
    seen_urls = set()
    seen_doc_numbers = {}
    seen_identities = {}
    all_candidates = []
    # 같은 문서가 뉴스 피드와 endorsed 표에 모두 있을 수 있다. 문서번호가
    # 뉴스 제목에 빠지는 경우가 있으므로 번호만으로 중복 제거하지 않는다.
    # 상세 페이지(게시일·상세 URL 보유)를 가진 뉴스 피드 항목을 먼저 채택하고,
    # 게시월만 있는 endorsed 표 행은 뒤에서 보완용으로만 쓰인다.
    for c in scoped + general + endorsed:
        doc_no = _extract_mdcg_no(c["title"])
        if c["url"] in seen_urls:
            continue
        seen_urls.add(c["url"])
        if doc_no and doc_no in seen_doc_numbers:
            _merge_candidate_metadata(seen_doc_numbers[doc_no], c)
            continue
        identity = _document_identity(c["title"])
        existing = seen_identities.get(identity)
        if existing is None:
            seen_identities[identity] = c
            if doc_no:
                seen_doc_numbers[doc_no] = c
            all_candidates.append(c)
            continue

        # 상세 페이지 항목(existing)의 제목/URL/상세 일자를 유지하되,
        # 카탈로그만 보유한 문서번호·PDF 링크는 보충한다.
        if doc_no and not _extract_mdcg_no(existing["title"]):
            existing.setdefault("doc_no_hint", doc_no)
        if doc_no:
            seen_doc_numbers.setdefault(doc_no, existing)
        _merge_candidate_metadata(existing, c)

    results = []
    for c in all_candidates:
        body_text, status = _fetch_detail(c["url"], c["title"], c.get("attachment_url"))
        # 2차 판정: 일반(EU 보건 전체) 피드 항목은 본문을 확보했을 때 본문에도
        # 명시적 의료기기 용어가 있는지 확인한다. 본문을 못 얻으면 1차 제목 판정을 따른다.
        if c.get("source") == "general":
            if body_text and not has_explicit_device_term(body_text):
                print(f"[mdcg][REJECT] 본문에 의료기기 용어 없음 → 제외: "
                      f"{c['title'][:90]} / {c['url']}")
                continue
            if not body_text:
                print(f"[mdcg][DEBUG] 일반 피드 본문 미확보 — 제목 판정만 적용: {c['title'][:90]}")
        doc_no = _extract_mdcg_no(c["title"]) or c.get("doc_no_hint") or c["title"][:40]

        prev = load_previous_snapshot("MDCG", doc_no)
        gap = generate_document_gap(
            prev,
            body_text or c["title"],
            title=c["title"],
            publisher="MDCG (EU)",
        )
        if body_text:
            save_snapshot("MDCG", doc_no, body_text)

        summary_source = None
        web_body = "웹페이지 본문" in (status or "")
        if body_text:
            summary = summarize(c["title"], body_text)
            summary_status = "web_extracted" if web_body else "pdf_extracted"
            summary_source = {
                "type": "web_page_text" if web_body else "official_document_excerpt",
                "url": c["url"],
                "text": body_text[:4000],
            }
        else:
            summary = f"[요약 오류] 공식 원문(첨부 PDF·웹 본문)을 확보·추출하지 못해 요약을 생성하지 않았습니다. ({status})"
            summary_status = "pdf_unavailable"
            summary_source = None
        results.append({
            "search_month": c["pub_date"][:7],
            "publish_date": c["pub_date"],
            "date_precision": "day" if len(c["pub_date"]) == 10 else "month",
            "effective_date": None,
            "publisher": "MDCG (EU)",
            "doc_no": doc_no,
            "title": c["title"],
            "summary": summary,
            "summary_status": summary_status,
            "summary_source": summary_source,
            "scope": guess_scope(c["title"] + " " + (body_text or ""), title=c["title"], publisher="MDCG (EU)"),
            "manufacturer_obligation": "★" if body_text and guess_manufacturer_obligation(c["title"], body_text) else "",
            "url": c["url"],
            "gap_analysis": gap,
        })
    return backfill_items(results), None


def _extract_mdcg_no(title):
    m = re.search(r"MDCG\s*\d{4}-\d+(\s*rev\.?\s*\d+)?", title, re.IGNORECASE)
    return m.group(0) if m else None


def _merge_candidate_metadata(existing, candidate):
    """상세 페이지 항목을 유지한 채 보조(카탈로그) 항목의 첨부·정밀 날짜만 보충한다."""
    if candidate.get("attachment_url") and not existing.get("attachment_url"):
        existing["attachment_url"] = candidate["attachment_url"]
    if len(candidate.get("pub_date", "")) > len(existing.get("pub_date", "")):
        existing["pub_date"] = candidate["pub_date"]


def _fetch_detail(url, title=None, attachment_url=None):
    res = fetch(url, respect_robots=False)
    if not res.ok:
        return "", res.error or "상세 페이지 접속 실패"

    # 목록/모음 페이지에는 여러 문서의 PDF 링크가 함께 있다. 제목과 같은
    # 행의 첨부만 선택하고, 일치하지 않으면 다른 문서를 fallback으로 쓰지 않는다.
    if not _is_specific_detail_url(url):
        file_url = _find_matching_attachment(res.text, title or "", url) or attachment_url
        if not file_url:
            return "", "PDF 첨부파일을 찾지 못함"
        file_url = urljoin(url, file_url)
        content = fetch_binary(file_url)
        if content:
            filename = parse_qs(urlparse(file_url).query).get("filename", ["file.pdf"])[0]
            text, extract_status = extract_text(content, filename)
            if text:
                return text, "OK (제목 일치 행의 첨부 원문)"
            return "", f"일치 첨부파일 추출 실패: {extract_status}"
        return "", "일치 첨부파일 다운로드 실패"

    dl = DOWNLOAD_RE.search(res.text)
    file_url = urljoin(url, dl.group("url")) if dl else (attachment_url or "")
    problems = []
    if file_url:
        qs = parse_qs(urlparse(file_url).query)
        filename = qs.get("filename", ["file.pdf"])[0]
        content = fetch_binary(file_url)
        if content:
            text, extract_status = extract_text(content, filename)
            if text:
                return text, "OK (첨부 원문)"
            problems.append(f"첨부파일 추출 실패: {extract_status}")
        else:
            problems.append("첨부파일 다운로드 실패")

    # 첨부 PDF가 없는 뉴스·공지(eNews, newsletter-archives 등)는 페이지 자체의
    # 본문이 원문이다. PDF만 찾고 포기하면 #216처럼 요약이 비어 pdf_unavailable로
    # 저장되므로, 상세 페이지의 보이는 본문 텍스트를 요약 근거로 사용한다.
    page_text = _visible_detail_text(res.text)
    if len(page_text) >= WEB_BODY_MIN_CHARS:
        status = "OK (웹페이지 본문)" + (f" — {', '.join(problems)}" if problems else "")
        return page_text, status
    problems.append("PDF 첨부파일을 찾지 못함")
    return "", " / ".join(problems)


def _is_specific_detail_url(url):
    """문서 하나를 가리키는 URL인지 확인한다.

    MDCG 목록에는 외부 법령·뉴스·이벤트 URL도 섞여 있으므로 도메인/경로를
    과도하게 제한하지 않는다. 대신 여러 문서의 첨부가 함께 있는 known
    collection page만 차단해 제목과 무관한 첫 PDF를 집지 않도록 한다.
    """
    parsed = urlparse(url or "")
    path = parsed.path.lower()
    if parsed.scheme != "https" or not parsed.netloc:
        return False
    return not (
        parsed.netloc == "health.ec.europa.eu"
        and path.endswith("/medical-devices-sector/new-regulations/guidance-mdcg-endorsed-documents-and-other-guidance_en")
    )


def _normalize_title(text):
    value = re.sub(r"^new\s+", "", text or "", flags=re.I)
    value = re.sub(r"\bMDCG\s*\d{4}-\d+(?:\s*rev.?\s*\d+)?\b", "", value, flags=re.I)
    value = re.sub(r"\bMDCG\b", "", value, flags=re.I)
    # 표의 Title 셀에는 "Position Paper:"가 붙기도 하고 빠지기도 한다.
    # 문서 동일성·첨부 매칭에서는 이 라벨을 무시한다.
    value = re.sub(r"\bposition\s+paper\b", "", value, flags=re.I)
    return re.sub(r"[^a-z0-9가-힣]+", " ", value.lower()).strip()

def _document_identity(title):
    """Stable identity for the same MDCG document across feed/catalog titles."""
    return _normalize_title(title)


def _row_title_matches(target, title_cell, row_text):
    if not target:
        return False
    if title_cell and (title_cell == target
                       or (len(title_cell) >= 8 and title_cell in target)
                       or target in title_cell):
        return True
    return target in row_text


def _find_matching_attachment(html, title, page_url):
    """모음 페이지에서 전달된 제목과 같은 표 행의 첨부 URL만 반환한다.

    각 행의 Title 셀(cells[1])을 기준으로 비교한다. 행 전체 텍스트로만 비교하면
    다른 문서 번호/설명이 섞인 행에서 엉뚱한 PDF를 집을 수 있다.
    """
    if BeautifulSoup is None:
        return None
    soup = BeautifulSoup(html or "", "html.parser")
    target = _normalize_title(title)
    fragment = urlparse(page_url or "").fragment
    root = soup.find(id=fragment) if fragment else None
    rows = []
    if root:
        table = root.find_next("table")
        if table:
            rows.extend(table.find_all("tr"))
    if not rows:
        rows = soup.find_all("tr")

    for row in rows:
        cells = row.find_all("td")
        title_cell = _normalize_title(cells[1].get_text(" ", strip=True)) if len(cells) > 1 else ""
        row_text = _normalize_title(row.get_text(" ", strip=True))
        if not _row_title_matches(target, title_cell, row_text):
            continue
        link = row.find("a", href=re.compile(r"/document/download/"))
        if link and link.get("href"):
            return urljoin(page_url, link["href"])
    return None


def _visible_detail_text(html):
    """상세 HTML에서 사용자에게 보이는 본문만 추출한다."""
    if BeautifulSoup is not None:
        soup = BeautifulSoup(html or "", "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "nav", "header", "footer"]):
            tag.decompose()
        main = soup.find("main") or soup.find("article") or soup.body or soup
        return re.sub(r"\s+", " ", main.get_text(" ", strip=True)).strip()

    text_only = re.sub(r"<(script|style|noscript|svg|nav|header|footer)[^>]*>.*?</\1>", " ", html or "", flags=re.I | re.S)
    text_only = re.sub(r"<[^>]+>", " ", text_only)
    return re.sub(r"\s+", " ", text_only).strip()


if __name__ == "__main__":
    found, block = run(today_only=True)
    print(f"오늘자 수집 {len(found)}건")
    for f in found:
        print(" -", f["title"], f["url"])
