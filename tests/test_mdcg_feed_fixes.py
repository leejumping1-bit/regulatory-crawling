"""MDCG(EU) 수집 소스·필터·중복 우선순위 회귀 테스트.

- 2026-11-13 이후 소식이 잘리지 않는지(섹션 피드 + 일반 피드 + RSS)
- 웨비나 항목 제외
- 상세 페이지(1차)가 endorsed 표(2차)보다 우선하고, 표의 PDF·정밀 날짜는 보충되는지
- 의료기기 1차 관련성 판정(단어 경계·비의료기기 제외)
- 상대/절대 PDF 링크 처리
"""
from types import SimpleNamespace

import pytest

from collectors import mdcg


FEED_HTML = """
<div>News announcement 2 December 2026
  <a href="/latest-updates/new-mdcg-2026-8-on-psur-2026-12-02_en">New MDCG 2026-8 on PSUR evaluation</a>
</div>
<div>News announcement 1 December 2026
  <a href="/latest-updates/webinar-medical-devices-2026-12-01_en">Watch it back! Webinar on medical devices</a>
</div>
<div>News announcement 5 November 2025
  <a href="/latest-updates/old-item-2025-11-05_en">Old MDCG item from 2025</a>
</div>
"""

RSS_XML = """<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Public Health | Latest updates</title>
<item>
  <title>New guidance document MDCG 2026-7 on Technical Documentation Assessment Report and PSUR evaluation</title>
  <link>https://health.ec.europa.eu/latest-updates/new-guidance-document-mdcg-2026-7-2026-11-26_en</link>
  <pubDate>Thu, 26 Nov 2026 00:00:00 +0100</pubDate>
</item>
<item>
  <title>Watch it back! Webinar on pilot coordinated assessment for medical devices</title>
  <link>https://ec.europa.eu/newsroom/sante/newsletter-archives/81425</link>
  <pubDate>Fri, 13 Nov 2026 00:00:00 +0100</pubDate>
</item>
<item>
  <title>HTA: JCA report on new ovarian cancer medicine published</title>
  <link>https://health.ec.europa.eu/latest-updates/hta-jca-2026-11-23_en</link>
  <pubDate>Mon, 23 Nov 2026 00:00:00 +0100</pubDate>
</item>
</channel></rss>
"""


def _fake_fetch(html=FEED_HTML, rss=RSS_XML):
    def fetch(url, **kwargs):
        if url == mdcg.SCOPED_RSS_URL or url == mdcg.GENERAL_RSS_URL:
            return SimpleNamespace(ok=True, text=rss, error=None, robots_disallowed=False)
        if "page=0" in url:
            return SimpleNamespace(ok=True, text=html, error=None, robots_disallowed=False)
        return SimpleNamespace(ok=True, text="", error=None, robots_disallowed=False)
    return fetch


def test_sources_use_sector_feed_and_rss_not_stale_new_regulations_feed():
    assert "/medical-devices-sector/latest-updates_en?page={page}" in mdcg.SCOPED_URL_TMPL
    assert "medical-devices-new-regulations" not in mdcg.SCOPED_URL_TMPL
    assert mdcg.SCOPED_RSS_URL.endswith("/node/12916/rss_en")
    assert mdcg.GENERAL_RSS_URL.endswith("/node/2/rss_en")


def test_sector_rss_fills_items_the_page_feed_would_miss(monkeypatch):
    """페이지 피드가 20건에서 끊겨도 RSS가 최신/과거 구간을 보완한다."""
    monkeypatch.setattr(mdcg, "fetch", _fake_fetch())
    items, error = mdcg._crawl_feed(
        mdcg.SCOPED_URL_TMPL, 2026, 1, False, require_keyword=False,
        source="scoped", rss_url=mdcg.SCOPED_RSS_URL,
    )
    assert error is None
    urls = {i["url"] for i in items}
    assert "https://health.ec.europa.eu/latest-updates/new-guidance-document-mdcg-2026-7-2026-11-26_en" in urls
    assert "https://health.ec.europa.eu/latest-updates/new-mdcg-2026-8-on-psur-2026-12-02_en" in urls
    # 수집 기간(2026-01) 이전 항목은 제외한다.
    assert "https://health.ec.europa.eu/latest-updates/old-item-2025-11-05_en" not in urls
    # RSS 항목은 원래 소스(1차 상세 피드) 표시를 유지한다.
    assert {i["source"] for i in items} == {"scoped"}


def test_rss_items_keep_their_day_precision(monkeypatch):
    monkeypatch.setattr(mdcg, "fetch", _fake_fetch())
    items, _ = mdcg._crawl_feed(
        mdcg.SCOPED_URL_TMPL, 2026, 1, False, require_keyword=False,
        source="scoped", rss_url=mdcg.SCOPED_RSS_URL,
    )
    mdcg7 = next(i for i in items if "MDCG 2026-7" in i["title"])
    assert mdcg7["pub_date"] == "2026-11-26"


def test_general_rss_applies_device_keyword_filter(monkeypatch):
    monkeypatch.setattr(mdcg, "fetch", _fake_fetch())
    items, _ = mdcg._crawl_feed(
        mdcg.GENERAL_URL_TMPL, 2026, 1, False, require_keyword=True,
        source="general", rss_url=mdcg.GENERAL_RSS_URL,
    )
    titles = [i["title"] for i in items]
    assert any("MDCG 2026-7" in t for t in titles)
    assert not any("ovarian cancer medicine" in t for t in titles)


def test_webinar_items_are_excluded_from_feeds_and_rss(monkeypatch):
    monkeypatch.setattr(mdcg, "fetch", _fake_fetch())
    scoped, _ = mdcg._crawl_feed(
        mdcg.SCOPED_URL_TMPL, 2026, 1, False, require_keyword=False,
        source="scoped", rss_url=mdcg.SCOPED_RSS_URL,
    )
    general, _ = mdcg._crawl_feed(
        mdcg.GENERAL_URL_TMPL, 2026, 1, False, require_keyword=False,
        source="general", rss_url=mdcg.GENERAL_RSS_URL,
    )
    for item in scoped + general:
        assert "webinar" not in item["title"].lower(), item["title"]
    # 웨비나가 아닌 같은 피드 항목은 남는다.
    assert any("MDCG 2026-8" in i["title"] for i in scoped)


@pytest.mark.parametrize(
    "title, expected",
    [
        ("New guidance document MDCG 2026-7 on PSUR evaluation", True),
        ("New revision of the MDCG Position Paper on SS(C)P in Eudamed", True),
        ("MDCG 2020-16 rev.5 - Guidance on Classification Rules for in vitro Diagnostic Medical Devices", True),
        ("New harmonised standards for medical devices", True),
        ("Update on vigilence and notified bodies", True),
        ("Implementing Regulation (EU) 2026/977 - conformity assessment", False),
        ("HTA: JCA report on new ovarian cancer medicine published", False),
        ("SCHEER - Final Opinion on cosmetics and SCCS", False),
        ("Workshop on tissues and cells", False),
        ("Live webinar: informative session on studio equipment", False),
        ("Medical devices and medicinal products combined", True),
        ("New UDI-DI rules for contact lenses", True),
    ],
)
def test_medical_device_relevance_uses_word_boundaries_and_exclusions(title, expected):
    assert mdcg._is_md_related(title) is expected


def test_detail_page_attachment_may_be_a_relative_url(monkeypatch):
    html = '<a href="/document/download/abc-123_en?filename=mdcg_2026-7_en.pdf">Download</a>'
    requested = []
    monkeypatch.setattr(mdcg, "fetch", lambda *a, **k: SimpleNamespace(ok=True, text=html, error=None))
    monkeypatch.setattr(mdcg, "fetch_binary", lambda url: requested.append(url) or b"pdf")
    monkeypatch.setattr(mdcg, "extract_text", lambda content, filename: ("MDCG 2026-7 text", "OK"))

    body, status = mdcg._fetch_detail(
        "https://health.ec.europa.eu/latest-updates/new-guidance-document-mdcg-2026-7-2026-11-26_en",
        "New guidance document MDCG 2026-7",
    )

    assert body == "MDCG 2026-7 text"
    assert requested == ["https://health.ec.europa.eu/document/download/abc-123_en?filename=mdcg_2026-7_en.pdf"]


def test_detail_page_falls_back_to_catalog_attachment_when_no_pdf_link(monkeypatch):
    requested = []
    monkeypatch.setattr(mdcg, "fetch", lambda *a, **k: SimpleNamespace(ok=True, text="<main>no pdf here</main>", error=None))
    monkeypatch.setattr(mdcg, "fetch_binary", lambda url: requested.append(url) or b"pdf")
    monkeypatch.setattr(mdcg, "extract_text", lambda content, filename: ("catalog pdf text", "OK"))

    body, status = mdcg._fetch_detail(
        "https://health.ec.europa.eu/latest-updates/some-news-2026-11-26_en",
        "Some news",
        "https://health.ec.europa.eu/document/download/cat-1?filename=catalog.pdf",
    )

    assert body == "catalog pdf text"
    assert requested == ["https://health.ec.europa.eu/document/download/cat-1?filename=catalog.pdf"]


def _stub_pipeline(monkeypatch, fetched):
    monkeypatch.setattr(mdcg, "load_previous_snapshot", lambda *a: None)
    monkeypatch.setattr(mdcg, "save_snapshot", lambda *a: None)
    monkeypatch.setattr(mdcg, "summarize", lambda title, body: "summary")
    monkeypatch.setattr(mdcg, "backfill_items", lambda items: items)

    def fake_fetch_detail(url, title=None, attachment_url=None):
        fetched.append({"url": url, "title": title, "attachment_url": attachment_url})
        return "Manufacturers shall keep technical documentation for the device.", "OK"

    monkeypatch.setattr(mdcg, "_fetch_detail", fake_fetch_detail)


def test_detail_page_item_wins_over_endorsed_row_and_keeps_catalog_attachment(monkeypatch):
    detail = {
        "title": "New guidance document MDCG 2026-7 on Technical Documentation Assessment Report and PSUR evaluation for Eudamed (MDR)",
        "url": "https://health.ec.europa.eu/latest-updates/new-guidance-document-mdcg-2026-7-2026-11-26_en",
        "pub_date": "2026-11-26",
        "source": "scoped",
    }
    catalog = {
        "title": "New MDCG 2026-7: Guidance on Technical Documentation Assessment Report and PSUR evaluation for Eudamed",
        "url": mdcg.ENDORSED_URL + "#mdcg-2026-7",
        "pub_date": "2026-11",
        "source": "endorsed",
        "attachment_url": "https://health.ec.europa.eu/document/download/cat-7?filename=mdcg_2026-7_en.pdf",
    }

    def fake_crawl(url_tmpl, since_year, since_month, today_only, require_keyword,
                   source="scoped", rss_url=None):
        return ([detail] if source == "scoped" else []), None

    monkeypatch.setattr(mdcg, "_crawl_feed", fake_crawl)
    monkeypatch.setattr(mdcg, "_crawl_endorsed_index", lambda *a: [catalog])
    fetched = []
    _stub_pipeline(monkeypatch, fetched)

    results, error = mdcg.run()

    assert error is None
    assert len(results) == 1
    item = results[0]
    assert item["url"] == detail["url"]
    assert item["publish_date"] == "2026-11-26"
    assert item["doc_no"] == "MDCG 2026-7"
    assert item["scope"] == "MDR"
    assert item["manufacturer_obligation"] == "★"
    # 상세 페이지에 PDF가 없을 때를 대비해 카탈로그 PDF 링크를 넘긴다.
    assert fetched[0]["attachment_url"] == catalog["attachment_url"]
    assert fetched[0]["url"] == detail["url"]


def test_catalog_row_is_skipped_when_detail_page_already_covers_the_document(monkeypatch):
    detail = {
        "title": "MDCG 2020-16 rev.5 - Guidance on Classification Rules for in vitro Diagnostic Medical Devices under Regulation (EU) 2017/746",
        "url": "https://health.ec.europa.eu/latest-updates/mdcg-2020-16-rev5-2026-09-09_en",
        "pub_date": "2026-09-09",
        "source": "scoped",
    }
    catalog = {
        "title": "MDCG 2020-16 rev.5: Guidance on Classification Rules for in vitro Diagnostic Medical Devices under Regulation (EU) 2017/746",
        "url": mdcg.ENDORSED_URL + "#mdcg-2020-16-rev-5",
        "pub_date": "2026-09",
        "source": "endorsed",
    }

    def fake_crawl(url_tmpl, since_year, since_month, today_only, require_keyword,
                   source="scoped", rss_url=None):
        return ([detail] if source == "scoped" else []), None

    monkeypatch.setattr(mdcg, "_crawl_feed", fake_crawl)
    monkeypatch.setattr(mdcg, "_crawl_endorsed_index", lambda *a: [catalog])
    fetched = []
    _stub_pipeline(monkeypatch, fetched)

    results, _ = mdcg.run()
    assert len(results) == 1
    assert results[0]["url"] == detail["url"]
    assert results[0]["publish_date"] == "2026-09-09"
    assert results[0]["scope"] == "체외진단 의료기기"
