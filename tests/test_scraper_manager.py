"""Unit tests for ScraperManager orchestration without network access."""

from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Generator, Iterator, List

from flask import Flask
import pytest

from app import create_app
from config import Config
from database.database import db
from database.models import News
from scraper.scraper_manager import ScraperManager


@pytest.fixture
def app() -> Generator[Flask, None, None]:
    """Create a clean Flask app with an in-memory database."""
    app_instance = create_app(
        {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"}
    )
    with app_instance.app_context():
        db.create_all()
        yield app_instance
        db.session.remove()
        db.drop_all()


class _DummyScraper:
    def __init__(self, source_name: str, articles: List[Dict[str, Any]]) -> None:
        self.SOURCE_NAME = source_name
        self._articles = articles

    def scrape(self) -> List[Dict[str, Any]]:
        return [dict(article) for article in self._articles]


class _FailingScraper:
    SOURCE_NAME = "Broken News"

    def scrape(self) -> List[Dict[str, Any]]:
        raise RuntimeError("feed unavailable")


class _FakeSheets:
    def __init__(self) -> None:
        self.synced: List[List[Dict[str, Any]]] = []

    def sync_articles(self, articles: List[Dict[str, Any]]) -> None:
        self.synced.append(articles)


def _article(url: str, title: str, source: str = "BBC News") -> Dict[str, Any]:
    return {
        "title": title,
        "source": source,
        "country": "UK",
        "published_date": datetime(2026, 7, 28, 12, 0, 0),
        "summary": "Summary text",
        "image_url": "https://example.com/img.jpg",
        "article_url": url,
    }


@contextmanager
def _no_validation(monkeypatch: pytest.MonkeyPatch, invalid_urls: set) -> Iterator[None]:
    monkeypatch.setattr(Config, "SCRAPER_VALIDATE_URLS", True)
    monkeypatch.setattr(
        "scraper.scraper_manager.is_valid_url",
        lambda url: url not in invalid_urls,
        raising=True,
    )
    yield


def test_default_scrapers_india_only(app: Flask) -> None:
    """Only the Times of India scraper is registered for the India edition."""
    manager = ScraperManager(sheets_service=_FakeSheets())
    assert [scraper.SOURCE_NAME for scraper in manager.scrapers] == ["Times of India"]


def test_process_articles_dedup_and_validation(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """In-batch duplicates, existing rows, and unreachable URLs are skipped."""
    existing = News(
        title="Already stored",
        source="BBC News",
        country="UK",
        published_date=datetime(2026, 7, 27, 12, 0, 0),
        summary="Old summary",
        image_url="https://example.com/old.jpg",
        article_url="https://example.com/existing",
    )
    db.session.add(existing)
    db.session.commit()

    manager = ScraperManager(sheets_service=_FakeSheets())
    batch = [
        _article("https://example.com/new-1", "New story one"),
        _article("https://example.com/new-1", "Duplicate in same batch"),
        _article("https://example.com/existing", "Already in database"),
        _article("https://example.com/missing", "Returns 404"),
    ]

    with _no_validation(monkeypatch, {"https://example.com/missing"}):
        result = manager._process_articles(batch)

    assert result == {"added": 1, "duplicates": 2, "invalid": 1}
    assert News.query.count() == 2
    stored = News.query.filter_by(article_url="https://example.com/new-1").one()
    assert stored.title == "New story one"


def test_run_all_scrapers_collects_stats_and_syncs_sheets(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full cycle aggregates per-source stats, survives scraper errors, and syncs Sheets."""
    sheets = _FakeSheets()
    manager = ScraperManager(sheets_service=sheets)
    manager.scrapers = [
        _DummyScraper(
            "BBC News",
            [
                _article("https://example.com/a", "Story A"),
                _article("https://example.com/bad", "Story Bad"),
            ],
        ),
        _DummyScraper(
            "Times of India",
            [_article("https://example.com/b", "Story B", source="Times of India")],
        ),
        _FailingScraper(),
    ]

    with _no_validation(monkeypatch, {"https://example.com/bad"}):
        stats = manager.run_all_scrapers()

    assert stats["new_added"] == 2
    assert stats["invalid_skipped"] == 1
    assert stats["duplicates_skipped"] == 0
    assert stats["errors"] == 1
    assert stats["sources"]["BBC News"] == {"extracted": 2, "added": 1, "duplicates": 0, "invalid": 1}
    assert stats["sources"]["Times of India"] == {"extracted": 1, "added": 1, "duplicates": 0, "invalid": 0}
    assert stats["sources"]["Broken News"]["extracted"] == 0
    assert News.query.count() == 2
    # Only the successful scrapers with articles reach Google Sheets.
    assert len(sheets.synced) == 2


def test_run_all_scrapers_busy_lock(app: Flask) -> None:
    """A concurrent cycle returns busy immediately instead of running scrapers."""
    manager = ScraperManager(sheets_service=_FakeSheets())
    busy_scraper = _DummyScraper("BBC News", [_article("https://example.com/a", "Story A")])
    manager.scrapers = [busy_scraper]

    acquired = ScraperManager._scrape_lock.acquire(blocking=False)
    assert acquired is True
    try:
        result = manager.run_all_scrapers()
    finally:
        ScraperManager._scrape_lock.release()

    assert result["busy"] is True
    assert News.query.count() == 0


def test_validation_can_be_disabled(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
    """Disabling URL validation persists every non-duplicate candidate."""
    monkeypatch.setattr(Config, "SCRAPER_VALIDATE_URLS", False)
    manager = ScraperManager(sheets_service=_FakeSheets())
    result = manager._process_articles([_article("https://example.com/x", "Story X")])
    assert result == {"added": 1, "duplicates": 0, "invalid": 0}
    assert News.query.count() == 1
