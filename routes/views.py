"""View routes module.

Provides Flask Blueprints for serving HTML frontend web pages.
"""

import logging
import math
import os
from typing import Any, Dict, List, Optional, Union

from flask import Blueprint, Response, current_app, render_template, send_from_directory
from sqlalchemy import func

from config import Config
from database.database import db, seed_fallback_articles
from database.models import News

logger = logging.getLogger(__name__)

views_bp: Blueprint = Blueprint("views", __name__)


@views_bp.route("/favicon.ico")
def favicon() -> Response:
    """Serve the SVG site icon for browsers that request /favicon.ico directly."""
    static_dir = os.path.join(current_app.root_path, "static")
    return send_from_directory(static_dir, "favicon.svg", mimetype="image/svg+xml")


@views_bp.route("/")
@views_bp.route("/index.html")
def index() -> Union[str, Response]:
    """Render the main news aggregator dashboard with server-side initial data.

    Returns:
        Union[str, Response]: Rendered HTML dashboard template string.
    """
    limit: int = max(1, min(Config.ITEMS_PER_PAGE, 60))
    news_items: List[News] = []
    source_rows: List[Any] = []
    total_count: int = 0
    total_countries: int = 0

    try:
        # Serverless cold starts start with an empty database; populate it
        # lazily on the first visit instead of rendering an empty newsroom.
        if News.query.count() == 0:
            seed_fallback_articles(current_app._get_current_object())
    except Exception as exc:
        logger.warning(f"Lazy seed check failed on dashboard view: {exc}")

    try:
        news_items = (
            News.query.order_by(News.published_date.desc(), News.id.desc())
            .limit(limit)
            .all()
        )
        total_count = News.query.count()
        total_countries = (
            db.session.query(func.count(func.distinct(News.country))).scalar() or 0
        )
        source_rows = (
            db.session.query(News.source, func.count(News.id))
            .group_by(News.source)
            .order_by(func.count(News.id).desc())
            .all()
        )
    except Exception as exc:
        logger.error(f"Error querying database for dashboard view: {exc}")

    sources: List[Dict[str, Any]] = [
        {"name": name, "count": count} for name, count in source_rows if name
    ]
    news_dicts: List[Dict[str, Any]] = [item.to_dict() for item in news_items]
    total_pages: int = max(1, math.ceil(total_count / limit)) if total_count else 0

    initial_data: Dict[str, Any] = {
        "page": 1,
        "limit": limit,
        "total_items": total_count,
        "total_pages": total_pages,
        "news": news_dicts,
        "sources": sources,
        "stats": {
            "total_articles": total_count,
            "total_sources": len(sources),
            "total_countries": int(total_countries),
        },
    }

    return render_template(
        "index.html",
        sources=sources,
        news=news_items,
        total_count=total_count,
        initial_data=initial_data,
    )


@views_bp.route("/article/<int:news_id>")
def article_detail(news_id: int) -> Union[str, Response]:
    """Render the full article details view page for a given news item.

    Args:
        news_id (int): Primary key ID of the news article.

    Returns:
        Union[str, Response]: Rendered HTML template or HTTP 404 response.
    """
    article: Optional[News] = db.session.get(News, news_id)
    if not article:
        logger.warning(f"Article detail requested for missing ID {news_id}")
        return render_template("404.html"), 404

    related: List[News] = (
        News.query.filter(News.source == article.source, News.id != article.id)
        .order_by(News.published_date.desc(), News.id.desc())
        .limit(3)
        .all()
    )
    return render_template("article.html", article=article, related=related)
