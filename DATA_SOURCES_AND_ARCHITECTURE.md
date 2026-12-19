# News Pulse — Data Sources, APIs & Architecture

This document describes where News Pulse gets its data, which endpoints it exposes, and how the system fits together. The site is currently an **India edition** focused on Times of India headlines.

---

## 1. Data Sources

### Active scraper

Only the following publisher is registered in `ScraperManager` and executed during scrape cycles:

| Source | Country | Feed URL | Notes |
| :--- | :--- | :--- | :--- |
| **Times of India** | IN | `https://timesofindia.indiatimes.com/rssfeedstopstories.cms` | RSS parsed with `feedparser`; summaries cleaned with BeautifulSoup. |

`config.py` also still defines RSS URL defaults for BBC News, TechCrunch, The Verge, Wired, CBC/Global News, ABC Australia, DW, and Japan Today, and legacy scraper modules exist under `scraper/`. Those publishers are **not** registered in `ScraperManager`, so they are not scraped.

### Fallback images

- If a feed item has no usable image, the UI falls back to a deterministic Picsum placeholder seeded from the article ID (`https://picsum.photos/seed/...`), and retries with the same fallback if an image fails to load.
- Images and excerpts belong to their original publishers; every card links to the source article.

### Banking snapshot data

The Markets section uses a **curated static snapshot** defined in `Config.FINANCIALS_BY_COUNTRY`. The dashboard requests `GET /api/financials?country=IN` and shows the Indian banking dataset. Other country datasets remain available through the API for `US`, `UK`, `CA`, `AU`, `DE`, `JP`, and `ALL`, but all are static curated values, not a live market feed. The API computes summary metrics (average daily move, gainers, average CET1 ratio) on the fly via `FinancialService`.

---

## 2. API Endpoints

All endpoints live under `routes/api.py` with prefix `/api`. Timestamps are naive UTC strings (`YYYY-MM-DD HH:MM:SS`).

### `GET /api/news`

Paginated articles. If the database is empty, the request first runs a throttled lazy seed scrape so cold/serverless instances return headlines instead of an empty list.

| Parameter | Type | Description |
| :--- | :--- | :--- |
| `page` | int | Page number, clamped to minimum 1 (default 1) |
| `limit` | int | Page size, clamped to 1–60 (default `ITEMS_PER_PAGE`, normally 9) |
| `source` | string | Substring match on publisher name (case-insensitive) |
| `country` | string | Optional API filter: exact 2-letter code (`IN`, `US`, `UK`, `CA`, `AU`, `DE`, `JP`). The UI no longer exposes this filter. |
| `category` | string | `Sports`, `Culture & Arts`, `Technology`, `Business`, `Politics`, `General`, or `all`. Unknown values match zero rows. |
| `search` / `q` | string | Case-insensitive substring match against title or summary |
| `sort` | string | `newest` (default) or `oldest` |

Category filtering mirrors `utils.classify_category`: URL path and headline signals are checked first in rule order, then summary keywords. Rules are evaluated case-insensitively in SQLite via `lower(column) REGEXP pattern`.

Example response:

```json
{
  "success": true,
  "page": 1,
  "limit": 9,
  "total_items": 45,
  "total_pages": 5,
  "has_next": true,
  "has_prev": false,
  "news": [
    {
      "id": 1,
      "title": "Example Headline",
      "source": "Times of India",
      "published_date": "2026-08-05 14:00:00",
      "summary": "Cleaned article text excerpt...",
      "image_url": "https://example.com/image.jpg",
      "article_url": "https://timesofindia.indiatimes.com/...",
      "country": "IN",
      "category": "Business",
      "created_at": "2026-08-05 14:05:00"
    }
  ]
}
```

### `GET /api/news/<id>`

Returns one article (`{"success": true, "news": {...}}`) or `404` with `{"success": false, "error": "..."}`.

### `GET /api/source/<source_name>`

Paginated articles for a publisher (substring match). Accepts `page` and `limit` with the same clamping as `/api/news`.

### `GET /api/sources`

Lists publishers present in the database with counts, ordered by count descending:

```json
{"success": true, "sources": [{"name": "Times of India", "count": 45}]}
```

### `GET /api/stats`

Returns dashboard totals:

```json
{
  "success": true,
  "stats": {
    "total_articles": 45,
    "total_sources": 1,
    "total_countries": 1,
    "latest_published": "2026-08-05 14:00:00"
  }
}
```

### `GET /api/financials`

Query parameter `country` accepts `IN` (used by the dashboard), `US`, `UK`, `CA`, `AU`, `DE`, `JP`, or `ALL` (default). Returns bank snapshot rows, summary metrics, and `updated_at` (the time the snapshot was served, UTC). Data comes from `config.py`, not a live market feed.

### `POST /api/scrape`

Triggers a scrape cycle immediately using `ScraperManager.run_all_scrapers()`.

- Success `200`: returns aggregated stats (`total_extracted`, `new_added`, `duplicates_skipped`, `invalid_skipped`, `errors`, per-source `sources`).
- Already running `409`: `{"success": false, "error": "A scrape cycle is already running..."}`. A process-wide lock prevents overlapping cycles.
- Duplicate URLs (existing in DB or repeated within a batch) are skipped.
- When URL validation is enabled (`SCRAPER_VALIDATE_URLS=1`), candidate URLs are checked concurrently with HTTP HEAD; 404/410 responses are skipped as invalid. Network timeouts do not discard live items.
- The automatic first-request lazy seed skips URL validation to keep cold starts fast.

### Error responses

- Unmatched `/api/*` route: JSON `404` (`{"success": false, "error": ...}`).
- Unsupported method on `/api/*`: JSON `405`.
- Unexpected API errors: JSON `500`.
- Non-API routes render `templates/404.html` or `templates/500.html`.

---

## 3. Architecture & Request Flow

```
External RSS feed (Times of India)
        │  feedparser + requests
        ▼
ScraperManager ── runs registered scraper(s)
        │  • in-batch + DB dedup (unique article_url)
        │  • concurrent URL validation (ThreadPoolExecutor)
        │  • process-wide scrape lock (409 on overlap)
        │  • optional Google Sheets sync (non-blocking)
        ▼
SQLite (Flask-SQLAlchemy)  data/news.db (or /tmp/news.db on Vercel)
  News(id, title, source, published_date, summary,
       image_url, article_url UNIQUE, country, created_at)
  category is computed by utils.classify_category (not stored)
        ▼
Flask app factory (app.py) ── api_bp + views_bp
  • API: /api/news, /api/news/<id>, /api/source/<name>,
         /api/sources, /api/stats, /api/financials, /api/scrape
  • Views: /, /article/<id>, /favicon.ico, error pages
        ▼
Frontend (templates/ + static/)
  • base.html shared layout; index.html server-renders first page
    and embeds initial hydration JSON
  • app.js fetches JSON with AbortController/race guards, renders cards,
    skeleton loaders, category chips, search, pagination,
    Indian markets panel, theme toggle, toasts
```

### Startup, lazy seeding & background scraping

- `create_app()` in `app.py` configures routes and initializes the schema only. It makes **no network requests** and starts **no threads** — safe for tests, WSGI servers, and Vercel (`api/index.py` exports `app = create_app()`).
- **Lazy seed:** the homepage (`/`) and `GET /api/news` check whether the database is empty. If so, they call `seed_fallback_articles()`, which runs one throttled scrape cycle with URL validation disabled. This makes fresh serverless instances (which start with an empty `/tmp/news.db`) show news on the first request. The seed is skipped under `TESTING` and retries at most once every 30 seconds.
- Running `python app.py` also starts an optional daemon thread (after a short 2-second delay) that runs a scrape cycle and then sleeps `SCRAPER_INTERVAL_SECONDS` (minimum 60 s, default 3600 s) between cycles.
- Disable that thread with `DISABLE_BACKGROUND_SCRAPER=1` for offline development or when relying on lazy seeding / manual ingestion.
- `FLASK_DEBUG=1` enables debug mode; the scraper thread is then started only in the reloader child process.

### Viewer behavior

- The homepage is server-rendered with the latest articles, so content is visible before JavaScript runs. `app.js` hydrates from the embedded `initialData` JSON and then handles category/search/pagination updates through `/api/news`.
- Search input is debounced (350 ms). Filter changes reset to page 1. URL query parameters (`page`, `category`, `search`) are kept in sync for shareable state. Legacy `country`, `source`, and `sort` URL parameters are ignored by the UI.
- The Markets panel always loads the Indian banking snapshot (`/api/financials?country=IN`); there is no region selector.
- The UI is India-focused and simplified: no region, publisher, or sort filter bar, no country badges on cards, and the hero shows an India edition stat.
