"""Unit tests for scraper configurations and date parsers.

Tests instantiation, feed URL values, and date parsing fallbacks.
"""

from typing import Any

from scraper.scraper_one import BBCNewsScraper
from scraper.scraper_two import TechCrunchScraper


def test_bbc_scraper_instantiation() -> None:
    """Test BBC Scraper configuration and source name."""
    scraper = BBCNewsScraper()
    assert scraper.SOURCE_NAME == "BBC News"
    assert "bbci.co.uk" in scraper.RSS_URL


def test_techcrunch_scraper_instantiation() -> None:
    """Test TechCrunch Scraper configuration and source name."""
    scraper = TechCrunchScraper()
    assert scraper.SOURCE_NAME == "TechCrunch"
    assert "techcrunch.com" in scraper.RSS_URL


def test_bbc_date_fallback() -> None:
    """Test scraper date parser with dummy feed entry."""
    from utils import parse_datetime

    class DummyEntry:
        published_parsed: Any = None
        published: Any = None

    dt = parse_datetime(DummyEntry())
    assert dt is not None


def test_base_scraper_unescapes_titles(monkeypatch: Any) -> None:
    """Feed titles and summaries with encoded HTML entities are decoded."""
    from scraper.base_scraper import BaseNewsScraper

    class DummyScraper(BaseNewsScraper):
        SOURCE_NAME = "Dummy News"
        RSS_URL = "https://example.com/rss.xml"
        COUNTRY_CODE = "IN"

    feed_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Dummy</title>
      <item>
        <title>Congress &amp;amp; BJP &amp;#39;quiz&amp;#39;</title>
        <link>https://example.com/story-1</link>
        <description>Markets &amp;amp; economy update</description>
      </item>
    </channel></rss>"""

    scraper = DummyScraper()
    monkeypatch.setattr(
        scraper, "fetch_feed_content", lambda url: feed_xml
    )
    articles = scraper.scrape()
    assert len(articles) == 1
    assert articles[0]["title"] == "Congress & BJP 'quiz'"
    assert "&" in articles[0]["summary"]
    assert "&amp;" not in articles[0]["summary"]
