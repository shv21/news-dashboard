"""Shared utility functions for the news-dashboard application.

Contains reusable helper utilities for HTML text cleaning, datetime parsing,
URL validation, article category classification, and seed image generation.
"""

import calendar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from bs4 import BeautifulSoup
import requests

from config import Config

# Category definitions: (Category Name, URL path hints, text keywords)
CATEGORY_DEFINITIONS: Tuple[
    Tuple[str, Tuple[str, ...], Tuple[str, ...]], ...
] = (
    (
        "Sports",
        ("sport", "sports"),
        (
            "sport",
            "sports",
            "football",
            "cricket",
            "match",
            "league",
            "olympics",
            "player",
            "stadium",
            "tournament",
            "championship",
            "tennis",
            "golf",
            "f1",
            "premier league",
        ),
    ),
    (
        "Culture & Arts",
        ("culture", "entertainment", "lifestyle"),
        (
            "culture",
            "cultural",
            "film",
            "movie",
            "music",
            "art",
            "arts",
            "actor",
            "actress",
            "novel",
            "cinema",
            "festival",
            "theater",
            "theatre",
            "fashion",
            "heritage",
            "celebrity",
        ),
    ),
    (
        "Technology",
        ("tech", "technology", "science"),
        (
            "tech",
            "technology",
            "ai",
            "artificial intelligence",
            "software",
            "hardware",
            "robot",
            "robotics",
            "cyber",
            "outer space",
            "spacecraft",
            "spacex",
            "astronaut",
            "satellite",
            "orbit",
            "telescope",
            "nasa",
            "gadget",
        ),
    ),
    (
        "Business",
        ("business", "economy", "finance"),
        (
            "business",
            "economy",
            "economic",
            "stock",
            "stocks",
            "market",
            "markets",
            "trade",
            "finance",
            "financial",
            "company",
            "inflation",
            "bank",
            "banking",
            "ceo",
        ),
    ),
    (
        "Politics",
        ("politics", "election", "government", "parliament"),
        (
            "politics",
            "political",
            "minister",
            "election",
            "parliament",
            "government",
            "president",
            "pm",
            "vote",
            "court",
            "law",
            "diplomacy",
            "military",
            "war",
        ),
    ),
)

# Pre-compiled regex rules: (URL Pattern, Keyword Pattern, Category Name)
CATEGORY_RULES: Tuple[Tuple[str, str, str], ...] = tuple(
    (
        r"/(?:" + "|".join(re.escape(term) for term in url_terms) + r")(?:/|$)",
        r"\b(?:" + "|".join(re.escape(kw) for kw in keywords) + r")\b",
        name,
    )
    for name, url_terms, keywords in CATEGORY_DEFINITIONS
)


def clean_html_text(html_content: Optional[str]) -> str:
    """Extract clean plain text from an HTML snippet using BeautifulSoup.

    Args:
        html_content (Optional[str]): HTML markup or text string.

    Returns:
        str: Stripped plain text string, or default fallback if empty.
    """
    if not html_content or not html_content.strip():
        return "No summary available."

    soup: BeautifulSoup = BeautifulSoup(html_content, "html.parser")
    text: str = " ".join(soup.get_text(" ").split())
    return text or "No summary available."


def _normalize_to_naive_utc(dt: datetime) -> datetime:
    """Convert a datetime to naive UTC.

    Args:
        dt (datetime): Aware or naive datetime instance.

    Returns:
        datetime: Naive UTC datetime.
    """
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def parse_datetime(parsed_entry: Any) -> datetime:
    """Extract and convert publication timestamp from an RSS feed entry into UTC.

    Checks `published_parsed`, `updated_parsed`, and RFC/ISO date strings in order.
    Always returns a naive UTC datetime so values compare consistently in SQLite.

    Args:
        parsed_entry (Any): RSS feed entry dictionary/object from feedparser.

    Returns:
        datetime: Parsed naive UTC datetime object, or current UTC as fallback.
    """
    # 1. Try structured UTC time tuples (published_parsed or updated_parsed)
    for attr in ("published_parsed", "updated_parsed", "created_parsed"):
        time_struct = getattr(parsed_entry, attr, None)
        if time_struct:
            try:
                # feedparser returns UTC struct_time; timegm avoids local TZ shift
                timestamp: int = calendar.timegm(time_struct)
                return datetime.fromtimestamp(timestamp, tz=timezone.utc).replace(
                    tzinfo=None
                )
            except (ValueError, OverflowError, TypeError):
                continue

    # 2. Try raw string dates (e.g. published / updated attributes)
    for attr in ("published", "updated", "created"):
        raw_value = getattr(parsed_entry, attr, None)
        if not raw_value or not isinstance(raw_value, str):
            continue

        try:
            return _normalize_to_naive_utc(parsedate_to_datetime(raw_value))
        except (TypeError, ValueError, IndexError, OverflowError):
            pass

        try:
            iso_value: str = raw_value.strip().replace("Z", "+00:00")
            return _normalize_to_naive_utc(datetime.fromisoformat(iso_value))
        except ValueError:
            continue

    # 3. Fallback to current UTC time
    return datetime.now(timezone.utc).replace(tzinfo=None)


def is_valid_url(url: str, timeout: Optional[int] = None) -> bool:
    """Verify whether an article URL is accessible via HTTP HEAD request.

    Args:
        url (str): Target URL string.
        timeout (Optional[int]): Request timeout in seconds. Defaults to Config timeout.

    Returns:
        bool: False if URL returns HTTP 404/410 or is malformed; True otherwise
        (assumed valid on timeout or blocked HEAD request to avoid dropping live feeds).
    """
    if not url or not url.strip():
        return False

    req_timeout: int = timeout or Config.SCRAPER_REQUEST_TIMEOUT
    headers: Dict[str, str] = {"User-Agent": Config.SCRAPER_USER_AGENT}

    try:
        response: requests.Response = requests.head(
            url, headers=headers, timeout=req_timeout, allow_redirects=True
        )
        return response.status_code not in (404, 410)
    except Exception:
        # Preserve live feeds on network timeout or connection reset
        return True


def classify_category(title: str, summary: str, url: str) -> str:
    """Classify a news article into a category based on URL and text keywords.

    Args:
        title (str): Article headline text.
        summary (str): Article summary excerpt.
        url (str): Article canonical URL.

    Returns:
        str: Category string ('Sports', 'Culture & Arts', 'Technology',
            'Business', 'Politics', or 'General').
    """
    primary_text: str = (title or "").lower()
    secondary_text: str = (summary or "").lower()
    article_url: str = url or ""

    # First pass: URL path and headline are the strongest signals.
    for url_pattern, text_pattern, category_name in CATEGORY_RULES:
        if re.search(url_pattern, article_url) or re.search(
            text_pattern, primary_text
        ):
            return category_name

    # Second pass: fall back to the summary when the headline is inconclusive.
    for _, text_pattern, category_name in CATEGORY_RULES:
        if re.search(text_pattern, secondary_text):
            return category_name

    return "General"


def get_category_definitions() -> Tuple[
    Tuple[str, Tuple[str, ...], Tuple[str, ...]], ...
]:
    """Return the list of category classification definitions.

    Returns:
        Tuple[Tuple[str, Tuple[str, ...], Tuple[str, ...]], ...]: Tuples of
        (category_name, url_terms, text_keywords).
    """
    return CATEGORY_DEFINITIONS


def generate_seed_image_url(
    seed_key: str, width: int = 600, height: int = 400
) -> str:
    """Generate a deterministic image URL based on MD5 hash of seed string.

    Args:
        seed_key (str): Unique seed key (e.g. article URL or headline).
        width (int): Image width in pixels. Defaults to 600.
        height (int): Image height in pixels. Defaults to 400.

    Returns:
        str: Deterministic Picsum image URL.
    """
    url_hash: str = hashlib.md5(seed_key.encode("utf-8")).hexdigest()
    return f"https://picsum.photos/seed/{url_hash}/{width}/{height}"
