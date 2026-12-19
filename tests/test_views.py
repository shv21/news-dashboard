"""Unit tests for HTML view routes and custom error pages."""

from datetime import datetime, timedelta
from typing import Generator

from flask import Flask
from flask.testing import FlaskClient
import pytest

from app import create_app
from database.database import db
from database.models import News


@pytest.fixture
def app() -> Generator[Flask, None, None]:
    """Create a clean test application with seeded in-memory data."""
    app_instance = create_app(
        {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"}
    )
    with app_instance.app_context():
        db.create_all()
        base_time = datetime(2026, 7, 28, 12, 0, 0)
        db.session.add_all(
            [
                News(
                    title="Global markets rally as inflation cools",
                    source="BBC News",
                    country="UK",
                    published_date=base_time,
                    summary="Stocks climbed after fresh economic data.",
                    image_url=None,
                    article_url="https://example.com/markets-1",
                ),
                News(
                    title="India unveils new artificial intelligence mission",
                    source="Times of India",
                    country="IN",
                    published_date=base_time - timedelta(hours=1),
                    summary="A national programme focused on healthcare and agriculture.",
                    image_url=None,
                    article_url="https://example.com/ai-1",
                ),
                News(
                    title="Central bank holds interest rates steady",
                    source="BBC News",
                    country="UK",
                    published_date=base_time - timedelta(hours=2),
                    summary="Policymakers watch inflation data closely.",
                    image_url=None,
                    article_url="https://example.com/rates-1",
                ),
            ]
        )
        db.session.commit()
        yield app_instance
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app: Flask) -> FlaskClient:
    """Return Flask test client."""
    return app.test_client()


def test_index_renders_dashboard_with_initial_data(client: FlaskClient) -> None:
    """Test homepage server-renders cards, filters, and hydration JSON."""
    res = client.get("/")
    assert res.status_code == 200
    html = res.get_data(as_text=True)

    for needle in (
        "News<span>Pulse</span>",
        "Top Stories",
        "Global markets rally as inflation cools",
        "Banking sector snapshot",
        'id="newsGrid"',
        'id="categoryChips"',
        'id="financialsGrid"',
        'id="searchInput"',
        'id="initialData"',
        "/static/css/style.css",
        "/static/js/app.js",
    ):
        assert needle in html

    # Old duplicated external/CDN assumptions and dead API controls are gone.
    assert "../static/" not in html
    assert "127.0.0.1:5000" not in html
    assert "apiUrlInput" not in html
    # India edition: region, publisher, sort, and reset filter bar removed.
    for removed_id in ("countrySelect", "sourceSelect", "sortSelect", "resetFiltersBtn"):
        assert f'id="{removed_id}"' not in html
    assert "All regions" not in html
    assert "All publishers" not in html
    assert "Newest first" not in html
    assert "India edition" in html


def test_article_detail_renders_related_articles(client: FlaskClient) -> None:
    """Test /article/<id> renders article details and related stories."""
    res = client.get("/article/1")
    assert res.status_code == 200
    html = res.get_data(as_text=True)
    assert "Global markets rally as inflation cools" in html
    assert "More from BBC News" in html
    assert "Central bank holds interest rates steady" in html
    assert "India unveils new artificial intelligence mission" not in html


def test_article_detail_missing_returns_404_page(client: FlaskClient) -> None:
    """Test /article/<missing> renders the custom 404 page."""
    res = client.get("/article/99999")
    assert res.status_code == 404
    html = res.get_data(as_text=True)
    assert "This story has moved off the front page." in html


def test_unknown_page_returns_custom_404(client: FlaskClient) -> None:
    """Test unmatched non-API routes render the custom 404 page."""
    res = client.get("/no-such-page")
    assert res.status_code == 404
    assert "This story has moved off the front page." in res.get_data(as_text=True)


def test_favicon_served(client: FlaskClient) -> None:
    """Test /favicon.ico returns the SVG site icon."""
    res = client.get("/favicon.ico")
    assert res.status_code == 200
    assert "svg" in (res.content_type or "")


def test_api_errors_remain_json(client: FlaskClient) -> None:
    """Test JSON 404 for an unmatched API endpoint (including POST)."""
    res = client.post("/api/not-a-route")
    assert res.status_code == 404
    assert res.is_json
    assert res.get_json()["success"] is False
