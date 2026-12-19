"""Scraper manager orchestration module.

Manages execution of registered news scrapers, handles article deduplication,
concurrent URL validation, database persistence, and Google Sheets sync.
"""

from concurrent.futures import ThreadPoolExecutor
import logging
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from config import Config
from database.database import db
from database.models import News
from scraper.base_scraper import BaseNewsScraper
from scraper.scraper_five import IndiaNewsScraper
from services.google_sheets_service import GoogleSheetsService
from utils import is_valid_url

logger = logging.getLogger(__name__)


class ScraperManager:
    """Orchestrates news scrapers, handles DB persistence and duplicate prevention."""

    # Shared across instances to prevent overlapping scrape cycles.
    _scrape_lock: threading.Lock = threading.Lock()

    def __init__(
        self,
        sheets_service: Optional[GoogleSheetsService] = None,
        validate_urls: Optional[bool] = None,
    ) -> None:
        """Initialize ScraperManager with registered scrapers and Google Sheets service.

        Args:
            sheets_service (Optional[GoogleSheetsService]): Optional injected
                Google Sheets service instance (primarily for testing).
            validate_urls (Optional[bool]): Override URL validation for this
                manager. ``None`` uses ``Config.SCRAPER_VALIDATE_URLS``.
        """
        # India edition: only Times of India is registered.
        self.scrapers: List[BaseNewsScraper] = [
            IndiaNewsScraper(),
        ]
        self.sheets_service: GoogleSheetsService = (
            sheets_service if sheets_service is not None else GoogleSheetsService()
        )
        self.validate_urls: Optional[bool] = validate_urls

    def _should_validate_urls(self) -> bool:
        """Return whether URL reachability validation is enabled."""
        if self.validate_urls is not None:
            return self.validate_urls
        return Config.SCRAPER_VALIDATE_URLS

    def validate_article_url(self, url: str) -> bool:
        """Verify whether an article URL is reachable via utility helper.

        Args:
            url (str): Article canonical URL string.

        Returns:
            bool: True if reachable, False if HTTP 404/410.
        """
        if not self._should_validate_urls():
            return True
        return is_valid_url(url)

    def _find_existing_articles(self, urls: List[str]) -> Dict[str, News]:
        """Fetch existing News records for a batch of URLs in one query.

        Args:
            urls (List[str]): Article URLs to look up.

        Returns:
            Dict[str, News]: Mapping of article_url -> existing News record.
        """
        if not urls:
            return {}
        existing_records = News.query.filter(News.article_url.in_(urls)).all()
        return {record.article_url: record for record in existing_records}

    @staticmethod
    def _update_placeholder_image(existing: News, art_data: Dict[str, Any]) -> None:
        """Refresh a duplicate article's generic placeholder image if possible.

        Args:
            existing (News): Existing database article record.
            art_data (Dict[str, Any]): Freshly scraped article attributes.
        """
        new_img: str = art_data.get("image_url", "")
        if new_img and existing.image_url and any(
            placeholder in existing.image_url for placeholder in ("default", "logo")
        ):
            existing.image_url = new_img

    def _validate_candidates(
        self, candidates: List[Dict[str, Any]]
    ) -> Tuple[List[Dict[str, Any]], int]:
        """Validate candidate article URLs concurrently.

        Args:
            candidates (List[Dict[str, Any]]): New article dicts to validate.

        Returns:
            Tuple[List[Dict[str, Any]], int]: Valid articles and invalid count.
        """
        if not candidates:
            return [], 0

        if not self._should_validate_urls():
            return list(candidates), 0

        max_workers: int = max(1, min(Config.SCRAPER_VALIDATION_WORKERS, len(candidates)))
        urls: List[str] = [art.get("article_url", "").strip() for art in candidates]

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            results: List[bool] = list(executor.map(is_valid_url, urls))

        valid_articles: List[Dict[str, Any]] = []
        invalid_count: int = 0
        for article, is_valid in zip(candidates, results):
            if is_valid:
                valid_articles.append(article)
            else:
                invalid_count += 1
                logger.warning(
                    "[ScraperManager] Skipping unreachable URL: "
                    f"{article.get('article_url')}"
                )
        return valid_articles, invalid_count

    def _process_articles(self, articles: List[Dict[str, Any]]) -> Dict[str, int]:
        """Deduplicate, validate, and persist a batch of scraped articles.

        Args:
            articles (List[Dict[str, Any]]): Scraped article dictionaries.

        Returns:
            Dict[str, int]: Counts of added, duplicate, and invalid articles.
        """
        added_count: int = 0
        duplicate_count: int = 0
        invalid_count: int = 0

        # Collapse duplicates inside the same scrape batch while preserving order.
        unique_articles: List[Dict[str, Any]] = []
        seen_urls: Set[str] = set()
        for art_data in articles:
            url: str = str(art_data.get("article_url", "")).strip()
            if not url:
                duplicate_count += 1
                continue
            art_data["article_url"] = url
            if url in seen_urls:
                duplicate_count += 1
                continue
            seen_urls.add(url)
            unique_articles.append(art_data)

        existing_map: Dict[str, News] = self._find_existing_articles(
            list(seen_urls)
        )

        candidates: List[Dict[str, Any]] = []
        for art_data in unique_articles:
            url = art_data["article_url"]
            existing: Optional[News] = existing_map.get(url)
            if existing is not None:
                self._update_placeholder_image(existing, art_data)
                duplicate_count += 1
                continue
            candidates.append(art_data)

        valid_articles, invalid_count = self._validate_candidates(candidates)

        for art_data in valid_articles:
            new_news = News(
                title=art_data["title"],
                source=art_data["source"],
                published_date=art_data.get("published_date"),
                summary=art_data.get("summary"),
                image_url=art_data.get("image_url"),
                article_url=art_data["article_url"],
                country=art_data.get("country", "IN"),
            )
            db.session.add(new_news)
            added_count += 1

        db.session.commit()
        return {
            "added": added_count,
            "duplicates": duplicate_count,
            "invalid": invalid_count,
        }

    def run_all_scrapers(self) -> Dict[str, Any]:
        """Execute all registered scrapers and persist new articles to DB and Sheets.

        Returns:
            Dict[str, Any]: Summary statistics dictionary of the scraping run.
            If another cycle is already running, returns ``{"busy": True, ...}``.
        """
        if not self._scrape_lock.acquire(blocking=False):
            logger.info("[ScraperManager] Scrape cycle already in progress; skipping.")
            return {"busy": True, "new_added": 0, "message": "Scrape already running."}

        stats: Dict[str, Any] = {
            "total_extracted": 0,
            "new_added": 0,
            "duplicates_skipped": 0,
            "invalid_skipped": 0,
            "errors": 0,
            "sources": {},
        }

        try:
            logger.info("[ScraperManager] Initiating news scraping cycle...")

            for scraper in self.scrapers:
                source_name: str = scraper.SOURCE_NAME
                stats["sources"][source_name] = {
                    "extracted": 0,
                    "added": 0,
                    "duplicates": 0,
                    "invalid": 0,
                }

                try:
                    articles: List[Dict[str, Any]] = scraper.scrape()
                    stats["sources"][source_name]["extracted"] = len(articles)
                    stats["total_extracted"] += len(articles)

                    result: Dict[str, int] = self._process_articles(articles)

                    stats["sources"][source_name]["added"] = result["added"]
                    stats["sources"][source_name]["duplicates"] = result["duplicates"]
                    stats["sources"][source_name]["invalid"] = result["invalid"]
                    stats["new_added"] += result["added"]
                    stats["duplicates_skipped"] += result["duplicates"]
                    stats["invalid_skipped"] += result["invalid"]

                    logger.info(
                        f"[ScraperManager] {source_name}: Added {result['added']} new "
                        f"articles ({result['duplicates']} duplicates, "
                        f"{result['invalid']} unreachable skipped)."
                    )

                    # Sync scraped articles to Google Sheets (non-blocking failure)
                    if articles:
                        try:
                            self.sheets_service.sync_articles(articles)
                        except Exception as sheet_err:
                            logger.error(
                                f"[ScraperManager] Google Sheets sync error for "
                                f"{source_name}: {sheet_err}"
                            )

                except Exception as exc:
                    db.session.rollback()
                    logger.error(
                        f"[ScraperManager] Scraper error for {source_name}: {exc}",
                        exc_info=True,
                    )
                    stats["errors"] += 1

            logger.info(
                "[ScraperManager] Scraping cycle finished. "
                f"Total Added: {stats['new_added']}, "
                f"Skipped: {stats['duplicates_skipped']}, "
                f"Unreachable: {stats['invalid_skipped']}"
            )
            return stats
        finally:
            self._scrape_lock.release()
