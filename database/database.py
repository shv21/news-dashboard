"""Database initialization and management module.

Provides functions to bind SQLAlchemy to the Flask app, set up database files,
create schema tables, and execute fallback seed scraping on demand.
"""

import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time
from typing import Optional

from flask import Flask, current_app, has_app_context
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine

from exceptions import DatabaseError

logger = logging.getLogger(__name__)

# Global SQLAlchemy database instance
db: SQLAlchemy = SQLAlchemy()

# Guards request-time fallback scraping on an empty database.
_seed_lock: threading.Lock = threading.Lock()
_last_seed_attempt: Optional[float] = None
_SEED_RETRY_SECONDS: float = 30.0


@event.listens_for(Engine, "connect")
def _register_sqlite_regexp(dbapi_connection: object, _connection_record: object) -> None:
    """Register a case-insensitive REGEXP function on SQLite connections.

    Older SQLAlchemy versions do not install a default ``regexp`` function for
    SQLite; this hook provides one so category filtering works across versions.
    Category patterns are lowercase and matched against lower(column), so newer
    SQLAlchemy's built-in case-sensitive function yields identical results.

    Args:
        dbapi_connection (object): Underlying DBAPI connection.
        _connection_record (object): SQLAlchemy connection pool record.
    """
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return

    def _regexp(pattern: Optional[str], value: Optional[str]) -> int:
        if pattern is None or value is None:
            return 0
        return 1 if re.search(pattern, str(value), flags=re.IGNORECASE) else 0

    dbapi_connection.create_function("regexp", 2, _regexp)


def _ensure_sqlite_directory(db_uri: str) -> Optional[str]:
    """Ensure directory exists for SQLite database file path.

    Args:
        db_uri (str): SQLAlchemy database connection string.

    Returns:
        Optional[str]: Resolved file path string if file-based SQLite; None otherwise.
    """
    if db_uri.startswith("sqlite:///") and not db_uri.startswith(
        "sqlite:///:memory:"
    ):
        db_path: str = db_uri.replace("sqlite:///", "", 1)
        db_dir: str = os.path.dirname(os.path.abspath(db_path))
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
        return db_path
    return None


def _copy_packaged_seed_db(app: Flask, db_path: str) -> None:
    """Copy packaged seed database to target db_path if target is missing or 0 bytes.

    Args:
        app (Flask): Flask application instance.
        db_path (str): Target SQLite database file path.
    """
    if app.config.get("TESTING"):
        return

    if not os.path.exists(db_path) or os.path.getsize(db_path) == 0:
        root: Path = (
            Path(app.root_path) if hasattr(app, "root_path") else Path.cwd()
        )
        seed_db: Path = root / "data" / "news.db"
        target_db: Path = Path(db_path).resolve()

        if seed_db.exists() and seed_db.resolve().as_posix() != target_db.as_posix():
            try:
                shutil.copy2(seed_db, db_path)
                logger.info(f"Copied packaged seed database to {db_path}")
            except Exception as copy_err:
                logger.warning(f"Could not copy seed database: {copy_err}")


def init_db(app: Flask) -> None:
    """Bind SQLAlchemy to the Flask application and initialize database tables.

    Ensures the target directory exists, copies a packaged seed database if the
    target is missing/empty, and creates missing database tables. This function
    performs no network calls; scraping is scheduled explicitly by the caller.

    Args:
        app (Flask): The Flask application instance.

    Raises:
        DatabaseError: If database table creation fails.
    """
    db.init_app(app)

    with app.app_context():
        try:
            db_uri: str = app.config.get("SQLALCHEMY_DATABASE_URI", "")
            db_path: Optional[str] = _ensure_sqlite_directory(db_uri)
            if db_path:
                _copy_packaged_seed_db(app, db_path)
        except Exception as err:
            logger.warning(f"Database setup warning: {err}")

        try:
            db.create_all()
        except Exception as create_err:
            logger.error(f"Failed to create database tables: {create_err}")
            raise DatabaseError(
                "Database table creation failed", details=str(create_err)
            ) from create_err


def seed_fallback_articles(app: Optional[Flask] = None) -> None:
    """Populate an empty database with freshly scraped headlines.

    Intended to be called lazily from request handlers (or explicitly at
    startup), never at import time. Attempts are throttled and non-blocking so
    an unreachable feed cannot stall every request; tests are skipped.

    Args:
        app (Optional[Flask]): Flask application instance. Defaults to the
            current application when called inside an app/request context.
    """
    global _last_seed_attempt

    if app is None:
        if not has_app_context():
            return
        app = current_app._get_current_object()

    if app.config.get("TESTING"):
        return

    now: float = time.monotonic()
    if (
        _last_seed_attempt is not None
        and now - _last_seed_attempt < _SEED_RETRY_SECONDS
    ):
        return

    if not _seed_lock.acquire(blocking=False):
        return

    try:
        from database.models import News
        from scraper.scraper_manager import ScraperManager

        with app.app_context():
            if News.query.count() > 0:
                return
            _last_seed_attempt = now
            logger.info(
                "Empty database detected. Running news scrapers for initial seed..."
            )
            # Skip per-URL HEAD checks for the first-request seed so cold starts
            # and Vercel requests stay fast; manual/background cycles still use
            # Config.SCRAPER_VALIDATE_URLS.
            manager: ScraperManager = ScraperManager(validate_urls=False)
            stats = manager.run_all_scrapers()
            if stats.get("busy"):
                logger.info("Initial seed skipped: a scrape cycle is already running.")
            else:
                logger.info(
                    "Initial seed finished: "
                    f"{stats.get('new_added', 0)} articles added."
                )
    except Exception as exc:
        logger.warning(f"Initial live article seed scraping failed: {exc}")
    finally:
        _seed_lock.release()
