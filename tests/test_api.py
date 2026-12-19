"""Unit tests for Flask API endpoints.

Tests fetching paginated news, source filtering, searching, and 404 responses.
"""

from datetime import datetime
from typing import Generator

from flask.testing import FlaskClient
import pytest

from app import create_app
from database.database import db
from database.models import News


@pytest.fixture
def client() -> Generator[FlaskClient, None, None]:
    """Create a clean Flask test client fixture initialized with in-memory database."""
    app = create_app(
        {"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"}
    )

    with app.app_context():
        db.create_all()

        # Seed sample data for API tests
        n1 = News(
            title="BBC News Sample",
            source="BBC News",
            published_date=datetime(2026, 7, 28, 10, 0, 0),
            summary="BBC summary text",
            image_url="https://example.com/bbc.jpg",
            article_url="https://example.com/bbc-1",
        )
        n2 = News(
            title="TechCrunch Sample AI Article",
            source="TechCrunch",
            published_date=datetime(2026, 7, 28, 11, 0, 0),
            summary="TechCrunch AI news summary",
            image_url="https://example.com/tc.jpg",
            article_url="https://example.com/tc-1",
            country="US",
        )
        n3 = News(
            title="Premier League title race tightens after late winner",
            source="BBC News",
            published_date=datetime(2026, 7, 28, 12, 0, 0),
            summary="A stoppage-time goal reshaped the football championship picture.",
            image_url="https://example.com/sport.jpg",
            article_url="https://example.com/sport-1",
            country="UK",
        )
        n4 = News(
            title="Global markets rally as inflation cools",
            source="BBC News",
            published_date=datetime(2026, 7, 28, 13, 0, 0),
            summary="Stocks climbed after fresh data showed technology shares leading gains.",
            image_url="https://example.com/business.jpg",
            article_url="https://example.com/story-global-markets",
            country="UK",
        )
        db.session.add_all([n1, n2, n3, n4])
        db.session.commit()

        yield app.test_client()

        db.session.remove()
        db.drop_all()


def test_get_news_endpoint(client: FlaskClient) -> None:
    """Test GET /api/news returns JSON array with correct count."""
    res = client.get("/api/news")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["total_items"] == 4
    assert len(data["news"]) == 4
    # Newest publication first by default
    assert data["news"][0]["title"] == "Global markets rally as inflation cools"
    assert "category" in data["news"][0]


def test_get_news_filter_by_source(client: FlaskClient) -> None:
    """Test GET /api/news filtering by news source name."""
    res = client.get("/api/news?source=BBC%20News")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 3
    assert all(item["source"] == "BBC News" for item in data["news"])


def test_get_news_search(client: FlaskClient) -> None:
    """Test GET /api/news search query matching title or summary."""
    res = client.get("/api/news?search=TechCrunch")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 1
    assert "TechCrunch" in data["news"][0]["source"]

    # Search also matches summary text.
    res = client.get("/api/news?search=stoppage-time")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 1
    assert data["news"][0]["category"] == "Sports"


def test_get_single_news(client: FlaskClient) -> None:
    """Test GET /api/news/<id> retrieving valid item by ID."""
    res = client.get("/api/news/1")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["news"]["id"] == 1


def test_get_news_category_filter(client: FlaskClient) -> None:
    """Test GET /api/news?category= filters by auto-classified category."""
    res = client.get("/api/news?category=Sports")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 1
    assert data["news"][0]["title"].startswith("Premier League")

    res = client.get("/api/news?category=Business")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 1
    assert data["news"][0]["category"] == "Business"

    # General matches only items that don't fit a specific category.
    res = client.get("/api/news?category=General")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 1
    assert data["news"][0]["title"] == "BBC News Sample"

    # Unknown category matches nothing instead of being ignored.
    res = client.get("/api/news?category=DoesNotExist")
    assert res.status_code == 200
    assert res.get_json()["total_items"] == 0


def test_get_news_pagination_clamped(client: FlaskClient) -> None:
    """Test pagination clamps negative pages and oversized limits."""
    res = client.get("/api/news?page=-5&limit=1000")
    assert res.status_code == 200
    data = res.get_json()
    assert data["page"] == 1
    assert data["limit"] == 60
    assert len(data["news"]) == 4

    res = client.get("/api/news?limit=2&page=2")
    assert res.status_code == 200
    data = res.get_json()
    assert data["page"] == 2
    assert data["total_pages"] == 2
    assert data["has_prev"] is True
    assert data["has_next"] is False
    assert len(data["news"]) == 2

    res = client.get("/api/news?page=999")
    assert res.status_code == 200
    assert res.get_json()["news"] == []


def test_country_filter(client: FlaskClient) -> None:
    """Test GET /api/news?country= filters by country code."""
    res = client.get("/api/news?country=uk")
    assert res.status_code == 200
    data = res.get_json()
    assert data["total_items"] == 2
    assert all(item["country"] == "UK" for item in data["news"])


def test_get_stats_endpoint(client: FlaskClient) -> None:
    """Test GET /api/stats returns aggregate newsroom statistics."""
    res = client.get("/api/stats")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    stats = data["stats"]
    assert stats["total_articles"] == 4
    assert stats["total_sources"] == 2
    assert stats["total_countries"] == 2
    assert stats["latest_published"] == "2026-07-28 13:00:00"


def test_unknown_api_route_returns_json_404(client: FlaskClient) -> None:
    """Test unmatched /api/* paths return JSON instead of an HTML error page."""
    res = client.get("/api/does-not-exist")
    assert res.status_code == 404
    assert res.is_json
    assert res.get_json()["success"] is False


def test_get_single_news_404(client: FlaskClient) -> None:
    """Test GET /api/news/999 returns HTTP 404 for missing ID."""
    res = client.get("/api/news/999")
    assert res.status_code == 404
    data = res.get_json()
    assert data["success"] is False
