"""Main application entrypoint module for Flask News Aggregator.

Provides the application factory, error handlers, CORS configuration, and an
opt-in background scraper daemon used when running the development server.
"""

import logging
import os
import threading
import time
from typing import Any, Dict, Optional

from flask import Flask, jsonify, render_template, request

from config import Config
from database.database import init_db
from routes.api import api_bp
from routes.views import views_bp
from scraper.scraper_manager import ScraperManager

# Configure root logger format
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def start_background_scraper(
    app: Flask, interval_seconds: Optional[int] = None
) -> threading.Thread:
    """Spawn a background daemon thread to scrape news periodically.

    Args:
        app (Flask): Flask application instance.
        interval_seconds (Optional[int]): Sleep duration between scrape cycles
            in seconds. Defaults to ``Config.SCRAPER_INTERVAL_SECONDS``.

    Returns:
        threading.Thread: Started background scraper daemon thread object.
    """
    sleep_interval: int = (
        interval_seconds
        if interval_seconds is not None
        else Config.SCRAPER_INTERVAL_SECONDS
    )

    def run_loop() -> None:
        # Short startup delay so the server can bind before hitting the network.
        time.sleep(2)
        while True:
            try:
                with app.app_context():
                    logger.info("[BackgroundScraper] Executing news update cycle...")
                    manager: ScraperManager = ScraperManager()
                    stats: Dict[str, Any] = manager.run_all_scrapers()
                    if stats.get("busy"):
                        logger.info(
                            "[BackgroundScraper] Previous cycle still running; skipped."
                        )
                    else:
                        logger.info(
                            "[BackgroundScraper] Cycle complete: "
                            f"{stats.get('new_added', 0)} new articles added "
                            f"({stats.get('invalid_skipped', 0)} unreachable skipped)."
                        )
            except Exception as exc:
                logger.error(
                    f"[BackgroundScraper] Unexpected error during update: {exc}"
                )

            time.sleep(max(60, sleep_interval))

    thread: threading.Thread = threading.Thread(
        target=run_loop, name="news-scraper", daemon=True
    )
    thread.start()
    return thread


def create_app(test_config: Optional[Dict[str, Any]] = None) -> Flask:
    """Application factory for Flask News Aggregator dashboard.

    Creating the app only configures routes and initializes the database schema.
    It never performs network requests or starts background threads, making it
    safe for tests and serverless/WSGI imports. Background scraping is started
    explicitly by the local server entrypoint.

    Args:
        test_config (Optional[Dict[str, Any]]): Optional testing configuration dict.

    Returns:
        Flask: Configured Flask application instance.
    """
    app: Flask = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Initialize SQLite Database & Tables (no network calls)
    init_db(app)

    # Register Blueprints
    app.register_blueprint(api_bp)
    app.register_blueprint(views_bp)

    # Enable CORS headers for cross-origin API clients
    @app.after_request
    def add_cors_headers(response: Any) -> Any:
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization"
        )
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return response

    # Custom Error Handlers
    @app.errorhandler(404)
    def page_not_found(error: Any) -> Any:
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "The requested API endpoint was not found.",
                    }
                ),
                404,
            )
        if app.debug:
            logger.warning(f"404 Error: {error}")
        return render_template("404.html"), 404

    @app.errorhandler(405)
    def method_not_allowed(error: Any) -> Any:
        if request.path.startswith("/api/"):
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "HTTP method not allowed for this endpoint.",
                    }
                ),
                405,
            )
        return render_template("404.html"), 405

    @app.errorhandler(500)
    def internal_server_error(error: Any) -> Any:
        logger.error(f"500 Internal Server Error: {error}")
        if request.path.startswith("/api/"):
            return (
                jsonify({"success": False, "error": "Internal server error"}),
                500,
            )
        return render_template("500.html"), 500

    return app


if __name__ == "__main__":
    app: Flask = create_app()
    debug_mode: bool = os.environ.get("FLASK_DEBUG", "0").strip().lower() in (
        "1",
        "true",
        "yes",
    )
    port: int = int(os.environ.get("PORT", "5000"))

    # Start one background scraper thread per serving process (reloader-aware).
    should_start_bg: bool = (
        os.environ.get("DISABLE_BACKGROUND_SCRAPER", "0").strip() != "1"
        and (not debug_mode or os.environ.get("WERKZEUG_RUN_MAIN") == "true")
    )
    if should_start_bg:
        logger.info("Initializing automatic background news scraper...")
        start_background_scraper(app)

    logger.info(f"Starting News Aggregator application at http://127.0.0.1:{port}")
    app.run(host="0.0.0.0", port=port, debug=debug_mode)
