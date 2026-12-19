"""API routes module.

Provides RESTful API JSON endpoints for querying news articles, source statistics,
dashboard stats, triggering background news scrapers, and retrieving bank data.
"""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Tuple

from flask import Blueprint, Response, current_app, jsonify, request
from sqlalchemy import and_, func, not_, or_, true
from sqlalchemy.sql.elements import ColumnElement

from config import Config
from database.database import db, seed_fallback_articles
from database.models import News
from scraper.scraper_manager import ScraperManager
from services.financial_service import FinancialService
from utils import CATEGORY_RULES

logger = logging.getLogger(__name__)

api_bp: Blueprint = Blueprint("api", __name__, url_prefix="/api")

DEFAULT_PAGE_SIZE: int = 9
MAX_PAGE_SIZE: int = 60


def _parse_pagination(default_limit: Optional[int] = None) -> Tuple[int, int]:
    """Parse and clamp pagination query parameters.

    Args:
        default_limit (Optional[int]): Default per-page limit.

    Returns:
        Tuple[int, int]: Safe (page, limit) integers.
    """
    page: int = request.args.get("page", 1, type=int) or 1
    limit: int = request.args.get(
        "limit", default_limit or DEFAULT_PAGE_SIZE, type=int
    ) or DEFAULT_PAGE_SIZE
    return max(1, page), max(1, min(limit, MAX_PAGE_SIZE))


def _build_category_condition(category: str) -> Optional[ColumnElement[bool]]:
    """Build a SQL condition mirroring ``utils.classify_category``.

    Classification checks URL path + headline first (in rule order), then falls
    back to the summary. Patterns are lowercase and matched against lower(column)
    so matching stays case-insensitive with SQLite's REGEXP implementation.

    Args:
        category (str): Category name (e.g. 'Technology') or 'general'.

    Returns:
        Optional[ColumnElement[bool]]: SQL filter expression, or None if no
        filtering is needed (unknown category names match nothing).
    """
    target: str = category.strip().lower()
    if not target:
        return None

    if target == "all":
        return None

    url_patterns: List[str] = []
    text_patterns: List[str] = []
    names: List[str] = []
    for url_pattern, text_pattern, category_name in CATEGORY_RULES:
        url_patterns.append(url_pattern)
        text_patterns.append(text_pattern)
        names.append(category_name)

    def _matches(column: Any, pattern: str) -> Any:
        expr = func.lower(func.coalesce(column, "")).op("REGEXP")(pattern)
        return expr

    # First pass signal: URL path OR headline matches.
    primary_conditions: List[Any] = [
        or_(
            _matches(News.article_url, url_pattern),
            _matches(News.title, text_pattern),
        )
        for url_pattern, text_pattern in zip(url_patterns, text_patterns)
    ]
    # Second pass signal: summary matches.
    summary_conditions: List[Any] = [
        _matches(News.summary, text_pattern) for text_pattern in text_patterns
    ]

    def _none_of(conditions: List[Any]) -> Any:
        if not conditions:
            return true()
        return not_(or_(*conditions))

    if target == "general":
        return and_(
            _none_of(primary_conditions),
            _none_of(summary_conditions),
        )

    if target not in {name.lower() for name in names}:
        # Unknown category: match nothing rather than silently ignoring the filter.
        return News.id.is_(None)

    index: int = [name.lower() for name in names].index(target)
    primary_win = and_(
        primary_conditions[index],
        _none_of(primary_conditions[:index]),
    )
    summary_fallback = and_(
        _none_of(primary_conditions),
        summary_conditions[index],
        _none_of(summary_conditions[:index]),
    )
    return or_(primary_win, summary_fallback)


def _build_filtered_news_query(
    source: Optional[str],
    country: Optional[str],
    search_query: Optional[str],
    sort_order: str = "newest",
    category: Optional[str] = None,
) -> Any:
    """Construct a filtered SQLAlchemy query for News articles.

    Args:
        source (Optional[str]): Source name filter.
        country (Optional[str]): Country ISO code filter.
        search_query (Optional[str]): Title or summary search query.
        sort_order (str): 'oldest' or 'newest' (default).
        category (Optional[str]): Category name filter or 'all'.

    Returns:
        Any: Configured SQLAlchemy Query object.
    """
    query = News.query

    # Filter by source name if provided and not 'all'
    if source and source.strip() and source.lower() != "all":
        query = query.filter(News.source.ilike(f"%{source.strip()}%"))

    # Filter by country code if provided and not 'all'
    if country and country.strip() and country.lower() != "all":
        c_code: str = country.strip().upper()
        query = query.filter(News.country == c_code)

    # Filter by classified category if provided
    if category and category.strip() and category.lower() != "all":
        condition = _build_category_condition(category)
        if condition is not None:
            query = query.filter(condition)

    # Search pattern match against title or summary
    if search_query and search_query.strip():
        search_pattern: str = f"%{search_query.strip()}%"
        query = query.filter(
            (News.title.ilike(search_pattern))
            | (News.summary.ilike(search_pattern))
        )

    # Sorting
    if sort_order == "oldest":
        return query.order_by(News.published_date.asc(), News.id.asc())
    return query.order_by(News.published_date.desc(), News.id.desc())


@api_bp.route("/news", methods=["GET"])
def get_all_news() -> Tuple[Response, int]:
    """Retrieve news articles with pagination, source, country, category, and search filters.

    Query Parameters:
        page (int): Page number (default: 1).
        limit (int): Number of items per page (default: 9, max: 60).
        source (str): Optional filter by source name.
        country (str): Optional filter by country code.
        category (str): Optional filter by classified category.
        search / q (str): Optional search pattern matching title or summary.
        sort (str): 'newest' (default) or 'oldest'.

    Returns:
        Tuple[Response, int]: JSON response containing paginated news items and HTTP code.
    """
    try:
        page, limit = _parse_pagination(Config.ITEMS_PER_PAGE)
        source: Optional[str] = request.args.get("source", None, type=str)
        country: Optional[str] = request.args.get("country", None, type=str)
        category: Optional[str] = request.args.get("category", None, type=str)
        search_query: Optional[str] = (
            request.args.get("search", None, type=str)
            or request.args.get("q", None, type=str)
        )
        sort_order: str = request.args.get("sort", "newest", type=str)

        # Populate a cold/empty database so clients do not receive an empty feed.
        if News.query.count() == 0:
            seed_fallback_articles(current_app._get_current_object())

        query = _build_filtered_news_query(
            source=source,
            country=country,
            search_query=search_query,
            sort_order=sort_order,
            category=category,
        )

        pagination = query.paginate(page=page, per_page=limit, error_out=False)

        return (
            jsonify(
                {
                    "success": True,
                    "page": pagination.page,
                    "limit": pagination.per_page,
                    "total_items": pagination.total,
                    "total_pages": pagination.pages,
                    "has_next": pagination.has_next,
                    "has_prev": pagination.has_prev,
                    "news": [item.to_dict() for item in pagination.items],
                }
            ),
            200,
        )

    except Exception as exc:
        logger.error(f"Error fetching news in GET /api/news: {exc}", exc_info=True)
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Internal server error fetching news.",
                }
            ),
            500,
        )


@api_bp.route("/news/<int:news_id>", methods=["GET"])
def get_single_news(news_id: int) -> Tuple[Response, int]:
    """Fetch a single detailed article by its primary key ID.

    Args:
        news_id (int): The unique identifier of the news article.

    Returns:
        Tuple[Response, int]: JSON response containing article dictionary and HTTP status.
    """
    try:
        article: Optional[News] = db.session.get(News, news_id)
        if not article:
            return (
                jsonify(
                    {
                        "success": False,
                        "error": f"News item with ID {news_id} not found.",
                    }
                ),
                404,
            )
        return jsonify({"success": True, "news": article.to_dict()}), 200
    except Exception as exc:
        logger.error(
            f"Error fetching news item {news_id} in GET /api/news/<id>: {exc}",
            exc_info=True,
        )
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"Internal server error retrieving news item {news_id}.",
                }
            ),
            500,
        )


@api_bp.route("/source/<string:source_name>", methods=["GET"])
def get_news_by_source(source_name: str) -> Tuple[Response, int]:
    """Fetch all news articles from a specified news source.

    Args:
        source_name (str): The name of the news source.

    Returns:
        Tuple[Response, int]: JSON response containing matching articles and HTTP code.
    """
    try:
        page, limit = _parse_pagination(Config.ITEMS_PER_PAGE)

        pagination = (
            News.query.filter(News.source.ilike(f"%{source_name.strip()}%"))
            .order_by(News.published_date.desc(), News.id.desc())
            .paginate(page=page, per_page=limit, error_out=False)
        )

        return (
            jsonify(
                {
                    "success": True,
                    "source": source_name,
                    "page": pagination.page,
                    "limit": pagination.per_page,
                    "total_items": pagination.total,
                    "total_pages": pagination.pages,
                    "news": [item.to_dict() for item in pagination.items],
                }
            ),
            200,
        )
    except Exception as exc:
        logger.error(
            f"Error fetching news for source '{source_name}': {exc}",
            exc_info=True,
        )
        return (
            jsonify(
                {
                    "success": False,
                    "error": f"Internal server error fetching articles for source '{source_name}'.",
                }
            ),
            500,
        )


@api_bp.route("/sources", methods=["GET"])
def get_sources_list() -> Tuple[Response, int]:
    """Retrieve list of unique available news sources and their article counts.

    Returns:
        Tuple[Response, int]: JSON response containing source statistics and HTTP status.
    """
    try:
        results = (
            db.session.query(News.source, func.count(News.id))
            .group_by(News.source)
            .order_by(func.count(News.id).desc())
            .all()
        )
        sources: List[Dict[str, Any]] = [
            {"name": name, "count": count} for name, count in results if name
        ]
        return jsonify({"success": True, "sources": sources}), 200
    except Exception as exc:
        logger.error(
            f"Error retrieving sources list in GET /api/sources: {exc}",
            exc_info=True,
        )
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Internal server error fetching sources.",
                }
            ),
            500,
        )


@api_bp.route("/stats", methods=["GET"])
def get_dashboard_stats() -> Tuple[Response, int]:
    """Return aggregate newsroom statistics for the dashboard hero section.

    Returns:
        Tuple[Response, int]: JSON response with total articles, sources,
        countries, and latest publication timestamp.
    """
    try:
        total_articles: int = News.query.count()
        total_sources: int = (
            db.session.query(func.count(func.distinct(News.source))).scalar() or 0
        )
        total_countries: int = (
            db.session.query(func.count(func.distinct(News.country))).scalar() or 0
        )
        latest_published = db.session.query(func.max(News.published_date)).scalar()
        latest_str: Optional[str] = (
            latest_published.strftime("%Y-%m-%d %H:%M:%S")
            if latest_published
            else None
        )
        return (
            jsonify(
                {
                    "success": True,
                    "stats": {
                        "total_articles": total_articles,
                        "total_sources": total_sources,
                        "total_countries": total_countries,
                        "latest_published": latest_str,
                    },
                }
            ),
            200,
        )
    except Exception as exc:
        logger.error(
            f"Error retrieving dashboard stats in GET /api/stats: {exc}",
            exc_info=True,
        )
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Internal server error fetching dashboard statistics.",
                }
            ),
            500,
        )


@api_bp.route("/scrape", methods=["POST"])
def trigger_scrape() -> Tuple[Response, int]:
    """Manually trigger news scrapers and return run statistics.

    Returns:
        Tuple[Response, int]: JSON response containing execution summary stats.
    """
    try:
        manager: ScraperManager = ScraperManager()
        stats: Dict[str, Any] = manager.run_all_scrapers()

        if stats.get("busy"):
            return (
                jsonify(
                    {
                        "success": False,
                        "error": (
                            "A scrape cycle is already running. "
                            "Please try again in a moment."
                        ),
                    }
                ),
                409,
            )

        return (
            jsonify(
                {
                    "success": True,
                    "message": "Scraping executed successfully.",
                    "stats": stats,
                }
            ),
            200,
        )
    except Exception as exc:
        logger.error(f"Error during POST /api/scrape: {exc}", exc_info=True)
        return (
            jsonify(
                {"success": False, "error": f"Scraping failed: {str(exc)}"}
            ),
            500,
        )


@api_bp.route("/financials", methods=["GET"])
def get_bank_financials() -> Tuple[Response, int]:
    """Return financial market data and metrics for major banking institutions by country.

    Returns:
        Tuple[Response, int]: JSON response containing bank data, summary metrics, and status.
    """
    try:
        country: str = (
            request.args.get("country", "all", type=str).strip().upper()
        )
        country_names: Dict[str, str] = Config.COUNTRY_NAMES

        selected_banks: List[Dict[str, Any]] = (
            FinancialService.get_banks_by_country(country)
        )
        summary_metrics: Dict[str, Any] = (
            FinancialService.calculate_summary_metrics(selected_banks)
        )
        updated_at_str: str = datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"
        )

        return (
            jsonify(
                {
                    "success": True,
                    "country": country,
                    "country_name": country_names.get(country, "Global"),
                    "financials": selected_banks,
                    "summary": summary_metrics,
                    "updated_at": updated_at_str,
                }
            ),
            200,
        )
    except Exception as exc:
        logger.error(f"Error retrieving financials data: {exc}", exc_info=True)
        return (
            jsonify(
                {
                    "success": False,
                    "error": "Internal server error retrieving financial data.",
                }
            ),
            500,
        )
