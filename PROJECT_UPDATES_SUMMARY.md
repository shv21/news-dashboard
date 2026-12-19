# News Aggregator & Google Sheets Integration - Comprehensive Summary

## 📌 Executive Summary
The project has been modified to integrate **Google Sheets** for permanent, continuous data storage while keeping all existing website and Flask backend functionality intact. News scraping is now focused strictly on **BBC News** and **Times of India**.

---

## 🛠️ Detailed File Changes & Additions

### 1. [NEW] `services/google_sheets_service.py`
- **Purpose**: Modular service handling all Google Sheets API interactions via `gspread` and `google-auth`.
- **Key Features**:
  - **Auto-Formatting**: Styles Row 1 as a fixed frozen header with bold white text on a dark navy background (`#1E293B`).
  - **Smart Categorization**: Automatically categorizes incoming articles into:
    - 🏀 `Sports` (Football, Cricket, F1, Tennis, Olympics, etc.)
    - 🎭 `Culture & Arts` (Film, Music, Cinema, Books, Fashion, etc.)
    - 💻 `Technology` (AI, Software, Robotics, Space, Cyber, etc.)
    - 📈 `Business` (Economy, Markets, Banking, Trade, Inflation, etc.)
    - 🏛️ `Politics` (Elections, Government, Parliament, PM, President, etc.)
    - 📰 `General` (Other general news)
  - **Deduplication & Forever Retention**: Checks existing article URLs in Column 6 before inserting. Preserves historical rows forever without duplicate entries.
  - **Non-Blocking Error Isolation**: Catches network/auth errors gracefully without impacting Flask website rendering or SQLite database operations.

---

### 2. [MODIFY] `scraper/scraper_manager.py`
- **Purpose**: Orchestrates news fetching and sync.
- **Key Changes**:
  - Restricted `self.scrapers` loop to strictly **BBC News** (`BBCNewsScraper`) and **Times of India** (`IndiaNewsScraper`).
  - Cleaned up unused scraper imports.
  - Added non-blocking invocation of `GoogleSheetsService().sync_articles(articles)` after each scraping cycle.

---

### 3. [MODIFY] `app.py`
- **Purpose**: Flask application entry point.
- **Key Changes**:
  - Added `start_background_scraper()` background thread worker.
  - Runs automatically on app startup and triggers a fresh news cycle every 1 hour in the background while `python app.py` is active.

---

### 4. [NEW] `.env` & `.env.example`
- **Purpose**: Environment configuration.
- **Keys**:
  - `GOOGLE_SHEET_NAME=newsData`
  - `GOOGLE_WORKSHEET_NAME=Sheet1`
  - `GOOGLE_CREDENTIALS_FILE=credentials.json`

---

### 5. [NEW] `credentials.json`
- **Purpose**: Contains Google Cloud Service Account credentials for authenticating with Google Sheets API (`my-first-project@newsdata-505204.iam.gserviceaccount.com`).

---

### 6. [MODIFY] `templates/index.html`
- **Purpose**: User interface dashboard.
- **Key Changes**:
  - Removed the unused Major Banks Financial Market Data section for a clean, news-focused UI.

---

### 7. [MODIFY] `requirements.txt` & `.gitignore`
- **Requirements**: Added `gspread>=6.0.0` and `google-auth>=2.0.0`.
- **Gitignore**: Added `.env`, `credentials.json`, `*.json`, and `data/*.db` to keep private keys and local databases safe from git commits.

---

### 8. [NEW] `tests/test_google_sheets.py`
- **Purpose**: Automated unit test suite verifying service initialization, duplicate prevention, and fallback handling (11/11 tests passing).

---

## 🚀 GitHub Repository Version Control
All changes have been committed and pushed to your remote repository:
- **Repository**: [`https://github.com/shv21/news-dashboard.git`](https://github.com/shv21/news-dashboard.git)
- **Branch**: `main`
- **Commits**:
  - `06e007e`: Add Google Sheets integration & step-by-step documentation
  - `475682f`: Add sheet ID support & diagnostic logging
  - `0342727`: Prioritize opening sheet by name `newsData`
  - `c585ccf`: Add automatic article category classification (Sports, Culture, Tech, Business, Politics)
  - `20d37f0`: Add background thread scraper for continuous daily syncing

---

## 📋 Google Sheet Column Layout

| Column | Header | Description |
| :--- | :--- | :--- |
| **A** | `Source` | News Publisher ("BBC News", "Times of India") |
| **B** | `Title` | Article Headline |
| **C** | `Author` | Newsroom / Reporter ("BBC Newsroom", "TOI Reporter") |
| **D** | `Published Date` | Publication timestamp (`YYYY-MM-DD HH:MM:SS`) |
| **E** | `Category` | `Sports`, `Culture & Arts`, `Technology`, `Business`, `Politics`, `General` |
| **F** | `URL` | Direct Article Link (Primary Unique Identifier) |
| **G** | `Summary` | Clean text summary of news story |
| **H** | `Scraped At` | Ingestion timestamp (`YYYY-MM-DD HH:MM:SS`) |

---

## Current Behavior Update

The notes above describe the original Google Sheets integration work and are kept as a historical record. Current behavior supersedes some earlier details:

- **Scraping scope (India edition):** `ScraperManager` registers only **Times of India**. Other legacy scraper modules (including BBC News) remain in `scraper/` but are not executed.
- **No import-time side effects:** `create_app()` performs no network requests and starts no background threads. A throttled request-time lazy seed populates an empty database on the first homepage or `/api/news` request (skipped under `TESTING`) so fresh serverless instances still show headlines. This keeps tests and serverless deployments (`api/index.py`) safe.
- **Background thread:** starts only when `app.py` runs as the main program, runs a cycle after a brief delay and then every `SCRAPER_INTERVAL_SECONDS` (default 3600 s). Set `DISABLE_BACKGROUND_SCRAPER=1` to opt out. Manual ingestion is available via `POST /api/scrape`.
- **Scraper reliability:** cycles are guarded by a shared lock (overlapping calls return HTTP 409), duplicate URLs are skipped in-batch and against the database, and candidate URLs are validated concurrently (404/410 responses are skipped). The initial lazy seed skips URL validation for speed.
- **UI redesign:** the frontend uses a shared `base.html` layout with a modern responsive editorial design, server-rendered initial articles, category chips, publisher and sort filters (the region filter has been removed), live search, pagination, light/dark theme toggle, toast notifications, article detail pages with related stories, and an Indian banking-sector snapshot panel (`/api/financials?country=IN` is backed by static configuration data, not live market prices).
- **API additions:** `/api/stats` and category filtering on `/api/news`; pagination is clamped; unmatched `/api/*` routes return JSON errors. The `country` query filter remains available on `/api/news` for API compatibility even though the UI no longer exposes it.
- **Tests:** the pytest suite uses in-memory SQLite and does not access the network.
- **Credentials:** never commit `credentials.json` or `.env`; both are gitignored. Use `.env.example` as a template.
