# News Pulse — India Newsroom Dashboard

A Python + Flask news aggregator that collects headlines from **Times of India** RSS feeds, stores them in SQLite, optionally mirrors them to Google Sheets, and presents them in a fast, responsive editorial dashboard focused on India.

The frontend is server-rendered with Jinja2 and progressively enhanced with vanilla JavaScript. It includes live search, category chips, publisher and sort filters, pagination, a light/dark theme, and an Indian banking-sector snapshot panel.

---

## Features

- **RSS ingestion** from one registered Indian publisher:
  - Times of India (IN) — `https://timesofindia.indiatimes.com/rssfeedstopstories.cms`
- **Duplicate prevention** using unique article URLs, including in-batch deduplication.
- **URL health checks** — unreachable links returning HTTP 404/410 are skipped; validation runs concurrently.
- **Automatic category classification** into Sports, Culture & Arts, Technology, Business, Politics, or General. Headline/URL signals take priority over summary text.
- **SQLite persistence** via SQLAlchemy with a Flask application factory.
- **Optional Google Sheets sync** — enabled automatically when valid `credentials.json` and sheet configuration are present; otherwise skipped without breaking scraping.
- **REST API** with pagination, category/country/source filters, keyword search, dashboard stats, bank snapshot data, and manual scrape triggering.
- **Modern responsive UI** built with Bootstrap 5, custom CSS, and Bootstrap Icons:
  - Server-rendered first page for immediate content
  - Debounced live search
  - Category chips, publisher and sort dropdowns (no region filter)
  - Smart pagination and empty/error states
  - Light/dark theme toggle with `localStorage` persistence
  - Indian banking snapshot cards (from the static curated dataset)
  - Toast notifications and loading skeletons
  - Article detail pages with publisher-related stories
  - Custom 404 and 500 pages
- **Lazy cold-start seeding** — if the database is empty on the first request (for example, a fresh serverless instance), a throttled scrape runs automatically so headlines appear right away.
- **No import-time side effects** — creating the app performs no network calls and starts no background threads. Safe for tests and serverless deploys.
- **Test suite** using pytest covering API routes, views, models, utilities, scraper orchestration, financial services, and Google Sheets integration.

---

## Project Structure

```
news-dashboard/
├── app.py                     # Application factory, error handlers, optional background scraper
├── api/index.py               # Serverless entrypoint exposing `app = create_app()`
├── config.py                  # Environment configuration, RSS feeds, bank snapshot data
├── exceptions.py              # Custom exception hierarchy
├── utils.py                   # HTML cleaning, UTC date parsing, URL validation, category rules
├── requirements.txt
├── .env.example
├── vercel.json
├── database/
│   ├── database.py            # SQLAlchemy instance, schema init, REGEXP helper
│   └── models.py              # News model + serialization (including computed category)
├── scraper/
│   ├── base_scraper.py        # Shared scraper base class
│   ├── scraper_manager.py     # Orchestration, dedup, concurrent validation, Sheets sync
│   ├── scraper_one.py         # BBC News scraper (legacy, not registered)
│   ├── scraper_five.py        # Times of India scraper (registered)
│   └── ...                    # Additional legacy scraper modules (not registered)
├── services/
│   ├── financial_service.py   # Banking snapshot metrics helpers
│   └── google_sheets_service.py
├── routes/
│   ├── api.py                 # JSON API endpoints
│   └── views.py               # HTML views: dashboard, article detail, favicon
├── templates/
│   ├── base.html              # Shared layout, navbar, footer, toast host
│   ├── _macros.html           # Reusable article card macro
│   ├── index.html             # Newsroom dashboard
│   ├── article.html           # Article detail + related stories
│   ├── 404.html
│   └── 500.html
├── static/
│   ├── css/style.css          # Theme tokens & responsive styles
│   ├── js/app.js              # Frontend controller
│   └── favicon.svg
├── data/                      # Local SQLite database (gitignored)
└── tests/                     # pytest suite
```

---

## Installation & Setup

Requires Python 3.11+ (tested on 3.11) and Git.

### Windows (PowerShell)

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

### macOS / Linux

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

---

## Running the Application

```powershell
.\venv\Scripts\python.exe app.py
# or, with an activated venv:
python app.py
```

Then open **http://127.0.0.1:5000**.

Startup behavior:

1. The SQLite database (`data/news.db`) and tables are created if missing.
2. When run via `python app.py`, a background daemon thread starts and runs a scrape cycle on startup and then hourly (`SCRAPER_INTERVAL_SECONDS`, default `3600`).
3. Importing `app` or using the `create_app()` factory **does not** scrape the web or start threads. On serverless platforms (e.g. Vercel via `api/index.py`) only the web app is served.
4. If the database is empty when the homepage or `/api/news` is requested, a throttled lazy scrape runs automatically (URL validation skipped for speed), so cold serverless instances and fresh deployments still show headlines.
5. To run the local server without automatic background scraping:

```powershell
$env:DISABLE_BACKGROUND_SCRAPER = "1"
.\venv\Scripts\python.exe app.py
```

### Environment Variables

Copy `.env.example` to `.env` (gitignored) and adjust as needed. All variables are optional.

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `PORT` | `5000` | Local server port for `app.py` |
| `FLASK_DEBUG` | `0` | Enable Flask debug mode (`1` / `true`) |
| `SECRET_KEY` | dev value | Flask secret key |
| `DATABASE_URL` | `sqlite:///data/news.db` | SQLAlchemy database URI |
| `ITEMS_PER_PAGE` | `9` | Default page size (clamped to 1–60 by the API) |
| `DISABLE_BACKGROUND_SCRAPER` | `0` | Set to `1` to skip the background thread in `app.py` |
| `SCRAPER_INTERVAL_SECONDS` | `3600` | Seconds between background scrape cycles (minimum 60) |
| `SCRAPER_REQUEST_TIMEOUT` | `10` | HTTP timeout for feed/URL requests |
| `SCRAPER_MAX_RETRIES` | `3` | Scraper retry setting |
| `SCRAPER_VALIDATE_URLS` | `1` | Set `0`/`false` to skip HEAD validation of article links |
| `SCRAPER_VALIDATION_WORKERS` | `8` | Concurrent URL validation workers |
| `GOOGLE_CREDENTIALS_FILE` | `credentials.json` | Service-account key file (optional) |
| `GOOGLE_SHEET_ID` | empty | Spreadsheet ID (optional fallback) |
| `GOOGLE_SHEET_NAME` | `My News Data` | Spreadsheet name |
| `GOOGLE_WORKSHEET_NAME` | `News` | Target tab name |

---

## REST API Reference

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/api/news` | `GET` | Paginated articles. Filters: `source`, `country`, `category`, `search` (or `q`), `sort` (`newest`/`oldest`), `page` (>= 1), `limit` (1–60, default 9). |
| `/api/news/<id>` | `GET` | Single article by ID (JSON 404 if missing). |
| `/api/source/<source_name>` | `GET` | Paginated articles from a publisher name (substring match). |
| `/api/sources` | `GET` | Publishers present in the database with article counts. |
| `/api/stats` | `GET` | Newsroom totals: articles, sources, countries, latest publication timestamp. |
| `/api/financials` | `GET` | Banking snapshot for `?country=IN|US|UK|CA|AU|DE|JP|ALL` (dashboard uses `IN`). Values come from the curated `Config.FINANCIALS_BY_COUNTRY` dataset; `updated_at` reflects when the snapshot was served. |
| `/api/scrape` | `POST` | Trigger a scrape cycle immediately. Returns HTTP `409` if a cycle is already running. |

Unmatched `/api/*` paths and unsupported API methods return JSON errors; non-API routes render the custom HTML error pages.

### Example: `GET /api/news?category=Technology&country=IN&page=1&limit=9`

```json
{
  "success": true,
  "page": 1,
  "limit": 9,
  "total_items": 3,
  "total_pages": 1,
  "has_next": false,
  "has_prev": false,
  "news": [
    {
      "id": 2,
      "title": "India unveils national artificial intelligence mission",
      "source": "Times of India",
      "published_date": "2026-07-28 11:00:00",
      "summary": "A national programme focused on healthcare and agriculture...",
      "image_url": "https://example.com/image.jpg",
      "article_url": "https://example.com/ai-1",
      "country": "IN",
      "category": "Technology",
      "created_at": "2026-07-28 11:05:00"
    }
  ]
}
```

Timestamps are naive UTC strings formatted as `YYYY-MM-DD HH:MM:SS`. The frontend parses them as UTC.

### Example: `POST /api/scrape`

```json
{
  "success": true,
  "message": "Scraping executed successfully.",
  "stats": {
    "total_extracted": 45,
    "new_added": 45,
    "duplicates_skipped": 0,
    "invalid_skipped": 0,
    "errors": 0,
    "sources": {
      "Times of India": {"extracted": 45, "added": 45, "duplicates": 0, "invalid": 0}
    }
  }
}
```

---

## Testing

```bash
python -m pytest -q
```

The test suite uses in-memory SQLite databases and does not access the network. It covers:

- API endpoints: filtering, category matching, pagination clamping, stats, JSON error responses
- View routes: server-rendered dashboard, article detail + related stories, 404 pages, favicon
- Models and serialization
- Utilities: UTC date parsing, category rules, URL validation behavior
- ScraperManager: deduplication, concurrent validation, lock/busy handling, Sheets sync isolation
- Financial service metrics and Google Sheets integration

---

## Notes & Limitations

- **Publishers**: only Times of India is currently registered in `ScraperManager` (India edition). Extra legacy scraper modules, including BBC News, remain in `scraper/` but are not wired in. The `/api/news` `country` filter is kept for API compatibility; the dashboard itself no longer shows a region filter.
- **Banking data**: the Markets section is a static, curated Indian banking snapshot from `config.py`, not a live market feed.
- **Categorization** is keyword/URL based and intentionally lightweight; stories covering multiple topics are assigned to the first matching category in rule order (Sports → Culture & Arts → Technology → Business → Politics → General).
- **Google Sheets sync** is best-effort and never blocks or fails a scrape cycle.
