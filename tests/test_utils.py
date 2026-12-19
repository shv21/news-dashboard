"""Unit tests for shared utility helpers."""

import calendar
from datetime import datetime, timezone
import time
from types import SimpleNamespace

import pytest

from utils import (
    classify_category,
    clean_html_text,
    get_category_definitions,
    is_valid_url,
    parse_datetime,
)


def test_parse_datetime_struct_time_is_utc() -> None:
    """Time tuples from feedparser must be treated as UTC, not local time."""
    entry = SimpleNamespace(
        published_parsed=time.gmtime(
            calendar.timegm((2026, 7, 28, 14, 30, 0, 0, 0, 0))
        )
    )
    assert parse_datetime(entry) == datetime(2026, 7, 28, 14, 30, 0)


def test_parse_datetime_offset_string_converted_to_utc() -> None:
    """Timezone-aware RFC date strings should be normalized to naive UTC."""
    entry = SimpleNamespace(published="Tue, 28 Jul 2026 14:30:00 +0530")
    assert parse_datetime(entry) == datetime(2026, 7, 28, 9, 0, 0)


def test_parse_datetime_iso_string() -> None:
    """ISO-8601 strings with offsets should normalize to naive UTC."""
    entry = SimpleNamespace(published="2026-07-28T14:30:00Z")
    assert parse_datetime(entry) == datetime(2026, 7, 28, 14, 30, 0)


def test_parse_datetime_fallback_is_naive_utc() -> None:
    """Missing dates should fall back to the current naive UTC time."""
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    result = parse_datetime(SimpleNamespace())
    after = datetime.now(timezone.utc).replace(tzinfo=None)
    assert result.tzinfo is None
    assert before <= result <= after


@pytest.mark.parametrize(
    ("title", "summary", "url", "expected"),
    [
        ("Premier League title race tightens", "A late goal in the football match", "https://x.com/news/a", "Sports"),
        ("New artificial intelligence mission launched", "AI programme for healthcare", "https://x.com/india/tech-1", "Technology"),
        ("Global markets rally as inflation cools", "Stocks climbed on economic data", "https://x.com/business/1", "Business"),
        ("Parliament passes election reform bill", "Lawmakers voted through the night", "https://x.com/world/1", "Politics"),
        ("Independent film festival opens", "Actors celebrate cinema and music", "https://x.com/1", "Culture & Arts"),
        ("City opens new public park", "Residents welcomed more green space", "https://x.com/news/city-park", "General"),
    ],
)
def test_classify_category(title: str, summary: str, url: str, expected: str) -> None:
    """Category classification matches URL paths and whole-word keywords."""
    assert classify_category(title, summary, url) == expected


def test_headline_takes_priority_over_summary() -> None:
    """A strong headline signal wins over incidental keywords in the summary."""
    assert (
        classify_category(
            "Global markets rally as inflation cools",
            "Technology shares led gains after fresh economic data.",
            "https://example.com/story-1",
        )
        == "Business"
    )


def test_summary_is_used_when_headline_is_inconclusive() -> None:
    """Summary keywords classify stories whose headline has no signal."""
    assert (
        classify_category(
            "Quarterly update from the region",
            "New artificial intelligence software launched for hospitals.",
            "https://example.com/news/update-1",
        )
        == "Technology"
    )


def test_generic_news_url_does_not_force_politics() -> None:
    """Generic /news/ URLs must not be classified as Politics."""
    assert classify_category("City opens new public park", "Green space", "https://www.bbc.com/news/articles/abc") == "General"


def test_category_definitions_expose_all_categories() -> None:
    """Category definitions expose name, URL hints, and keywords for each group."""
    names = [name for name, _, _ in get_category_definitions()]
    assert names == ["Sports", "Culture & Arts", "Technology", "Business", "Politics"]
    assert all(urls and keywords for _, urls, keywords in get_category_definitions())


def test_clean_html_text_strips_markup() -> None:
    """HTML snippets are converted into collapsed plain text."""
    assert clean_html_text("<p>Hello <b>world</b>   again</p>") == "Hello world again"
    assert clean_html_text("   ") == "No summary available."
    assert clean_html_text(None) == "No summary available."


class _DummyResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


@pytest.mark.parametrize(
    ("status", "expected"),
    [(200, True), (301, True), (403, True), (404, False), (410, False)],
)
def test_is_valid_url_status_handling(monkeypatch: pytest.MonkeyPatch, status: int, expected: bool) -> None:
    """Only 404/410 should mark a candidate URL as invalid."""

    def fake_head(*args, **kwargs):
        return _DummyResponse(status)

    monkeypatch.setattr("utils.requests.head", fake_head)
    assert is_valid_url("https://example.com/article") is expected
    assert is_valid_url("   ") is False


def test_is_valid_url_treats_network_error_as_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    """Timeouts and connection errors should not drop live feed items."""

    def fake_head(*args, **kwargs):
        raise TimeoutError("simulated timeout")

    monkeypatch.setattr("utils.requests.head", fake_head)
    assert is_valid_url("https://example.com/article") is True
