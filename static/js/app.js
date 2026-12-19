/**
 * News Pulse — Frontend Controller
 * Handles filtering, pagination, search, theme switching, market snapshot,
 * manual scraping, and toast notifications. No external JS dependencies
 * beyond Bootstrap's bundle.
 */
(function () {
    'use strict';

    const API = {
        news: '/api/news',
        sources: '/api/sources',
        stats: '/api/stats',
        financials: '/api/financials',
        scrape: '/api/scrape'
    };

    const THEME_KEY = 'np-theme';

    let initialData = null;
    const initialDataEl = document.getElementById('initialData');
    if (initialDataEl) {
        try {
            initialData = JSON.parse(initialDataEl.textContent || 'null');
        } catch (err) {
            console.warn('Unable to parse initial dashboard data:', err);
            initialData = null;
        }
    }

    // ---------------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------------
    function escapeHtml(value) {
        return String(value == null ? '' : value).replace(/[&<>"']/g, function (ch) {
            return {
                '&': '&amp;',
                '<': '&lt;',
                '>': '&gt;',
                '"': '&quot;',
                "'": '&#39;'
            }[ch];
        });
    }

    function byId(id) {
        return document.getElementById(id);
    }

    function prefersReducedMotion() {
        return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    }

    function parseApiDate(value) {
        if (!value) return null;
        let candidate = String(value).trim();
        if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(candidate)) {
            // API timestamps are naive UTC strings.
            candidate = candidate.replace(' ', 'T') + 'Z';
        }
        const parsed = new Date(candidate);
        return Number.isNaN(parsed.getTime()) ? null : parsed;
    }

    function formatRelativeTime(value) {
        const date = parseApiDate(value);
        if (!date) return 'Recent';
        const diffMs = Date.now() - date.getTime();
        const minutes = Math.floor(diffMs / 60000);
        if (minutes < 1) return 'Just now';
        if (minutes < 60) return `${minutes}m ago`;
        const hours = Math.floor(minutes / 60);
        if (hours < 24) return `${hours}h ago`;
        const days = Math.floor(hours / 24);
        if (days < 7) return `${days}d ago`;
        return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' });
    }

    function formatFullDate(value) {
        const date = parseApiDate(value);
        if (!date) return '';
        return date.toLocaleString('en-US', {
            month: 'short', day: 'numeric', year: 'numeric',
            hour: 'numeric', minute: '2-digit', timeZone: 'UTC'
        }) + ' UTC';
    }

    // ---------------------------------------------------------------------
    // Theme toggle
    // ---------------------------------------------------------------------
    function initTheme() {
        const root = document.documentElement;
        const toggle = byId('themeToggle');
        const icon = byId('themeIcon');

        function paintIcon() {
            if (!icon) return;
            const isDark = root.getAttribute('data-bs-theme') === 'dark';
            icon.className = isDark ? 'bi bi-sun' : 'bi bi-moon-stars';
            if (toggle) {
                toggle.setAttribute('title', isDark ? 'Switch to light mode' : 'Switch to dark mode');
            }
        }

        paintIcon();

        if (toggle) {
            toggle.addEventListener('click', function () {
                const next = root.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
                root.setAttribute('data-bs-theme', next);
                try {
                    localStorage.setItem(THEME_KEY, next);
                } catch (err) { /* storage may be unavailable */ }
                paintIcon();
            });
        }
    }

    // ---------------------------------------------------------------------
    // Toast notifications
    // ---------------------------------------------------------------------
    function createToast() {
        const toastEl = byId('liveToast');
        const messageEl = byId('toastMessage');
        const iconEl = byId('toastIcon');
        const icons = {
            success: 'bi-check-circle-fill',
            error: 'bi-exclamation-triangle-fill',
            info: 'bi-info-circle-fill'
        };

        return function showToast(message, type) {
            if (!toastEl || !messageEl || typeof bootstrap === 'undefined') return;
            const toastType = icons[type] ? type : 'info';
            toastEl.dataset.type = toastType;
            if (iconEl) {
                iconEl.innerHTML = `<i class="bi ${icons[toastType]}"></i>`;
            }
            messageEl.textContent = message;
            bootstrap.Toast.getOrCreateInstance(toastEl, {
                delay: toastType === 'error' ? 5200 : 4200
            }).show();
        };
    }

    // ---------------------------------------------------------------------
    // Fetch latest (scraper trigger)
    // ---------------------------------------------------------------------
    function initScrapeButton(showToast, onDone) {
        const btn = byId('scrapeBtn');
        if (!btn) return;

        const icon = byId('scrapeIcon');
        const spinner = byId('scrapeSpinner');
        const label = byId('scrapeLabel');

        function setLoading(isLoading) {
            btn.disabled = isLoading;
            btn.setAttribute('aria-busy', isLoading ? 'true' : 'false');
            if (icon) icon.hidden = isLoading;
            if (spinner) spinner.hidden = !isLoading;
            if (label) label.textContent = isLoading ? 'Fetching…' : 'Fetch latest';
        }

        async function runScrape() {
            if (btn.disabled) return;
            setLoading(true);
            showToast('Fetching the latest headlines from publishers…', 'info');

            try {
                const response = await fetch(API.scrape, {
                    method: 'POST',
                    headers: { 'Accept': 'application/json' }
                });
                let data = null;
                try {
                    data = await response.json();
                } catch (err) { /* handled below */ }

                if (!response.ok || !data || !data.success) {
                    throw new Error((data && data.error) || `Request failed (${response.status})`);
                }

                const stats = data.stats || {};
                const added = Number(stats.new_added) || 0;
                const duplicates = Number(stats.duplicates_skipped) || 0;
                const invalid = Number(stats.invalid_skipped) || 0;
                const details = [`${added} new article${added === 1 ? '' : 's'} added`];
                if (duplicates) details.push(`${duplicates} already known`);
                if (invalid) details.push(`${invalid} unreachable skipped`);
                showToast(`Newsroom synced — ${details.join(', ')}.`, 'success');

                if (typeof onDone === 'function') onDone(stats);
            } catch (err) {
                showToast(err.message || 'Unable to fetch the latest news right now.', 'error');
            } finally {
                setLoading(false);
            }
        }

        btn.addEventListener('click', runScrape);
    }

    // ---------------------------------------------------------------------
    // Dashboard controller
    // ---------------------------------------------------------------------
    function initDashboard(showToast) {
        const grid = byId('newsGrid');
        if (!grid) return null;

        const searchInput = byId('searchInput');
        const searchForm = byId('searchForm');
        const clearSearchBtn = byId('clearSearchBtn');
        const countrySelect = byId('countrySelect');
        const sourceSelect = byId('sourceSelect');
        const sortSelect = byId('sortSelect');
        const resetFiltersBtn = byId('resetFiltersBtn');
        const emptyState = byId('emptyState');
        const emptyStateResetBtn = byId('emptyStateResetBtn');
        const emptyStateScrapeBtn = byId('emptyStateScrapeBtn');
        const paginationNav = byId('paginationNav');
        const paginationList = byId('paginationList');
        const newsCounter = byId('newsCounter');
        const loadingStatus = byId('loadingStatus');
        const categoryChips = byId('categoryChips');

        const state = {
            page: 1,
            limit: 9,
            source: 'all',
            country: 'all',
            category: 'all',
            search: '',
            sort: 'newest',
            totalItems: 0,
            totalPages: 0,
            articles: [],
            sources: []
        };

        let requestSeq = 0;
        let controller = null;
        let searchTimer = null;

        // -----------------------------------------------------------------
        // URL sync
        // -----------------------------------------------------------------
        function readUrlState() {
            const params = new URLSearchParams(window.location.search);
            const keys = ['page', 'source', 'country', 'category', 'search', 'sort'];
            const hasAny = keys.some(function (key) { return params.has(key); });
            return {
                hasAny: hasAny,
                page: Math.max(1, parseInt(params.get('page') || '1', 10) || 1),
                source: params.get('source') || 'all',
                country: params.get('country') || 'all',
                category: params.get('category') || 'all',
                search: params.get('search') || '',
                sort: params.get('sort') === 'oldest' ? 'oldest' : 'newest'
            };
        }

        function syncUrl() {
            const params = new URLSearchParams();
            if (state.page > 1) params.set('page', String(state.page));
            if (state.source !== 'all') params.set('source', state.source);
            if (state.country !== 'all') params.set('country', state.country);
            if (state.category !== 'all') params.set('category', state.category);
            if (state.search) params.set('search', state.search);
            if (state.sort !== 'newest') params.set('sort', state.sort);
            const query = params.toString();
            const nextUrl = window.location.pathname + (query ? '?' + query : '') + (window.location.hash || '');
            try {
                window.history.replaceState(null, '', nextUrl);
            } catch (err) { /* ignore history restrictions */ }
        }

        // -----------------------------------------------------------------
        // Rendering
        // -----------------------------------------------------------------
        function articleCard(article, index) {
            const title = article.title || 'Untitled article';
            const sourceName = article.source || 'News Source';
            const summary = article.summary || 'No summary available for this story.';
            const category = article.category || 'General';
            const country = String(article.country || 'US').toUpperCase();
            const articleUrl = article.article_url || '#';
            const fallback = `https://picsum.photos/seed/np-${encodeURIComponent(String(article.id != null ? article.id : title))}/800/520`;
            const imageUrl = article.image_url || fallback;
            const delay = Math.min((index || 0) * 40, 280);
            const summaryLink = article.id != null
                ? `<a href="/article/${encodeURIComponent(String(article.id))}" class="np-link-muted">Summary <i class="bi bi-arrow-right ms-1"></i></a>`
                : '<span></span>';

            return `
                <article class="col-12 col-md-6 col-xl-4 np-reveal" style="--delay:${delay}ms">
                    <div class="np-card news-card h-100">
                        <a href="${escapeHtml(articleUrl)}" target="_blank" rel="noopener noreferrer"
                           class="np-card-media" aria-label="Read ${escapeHtml(title)} on ${escapeHtml(sourceName)}">
                            <img src="${escapeHtml(imageUrl)}" data-fallback="${escapeHtml(fallback)}"
                                 onerror="this.onerror=null;this.src=this.dataset.fallback;"
                                 alt="" loading="lazy" decoding="async" class="np-card-img">
                            <span class="np-source-badge">${escapeHtml(sourceName)}</span>
                            <span class="np-country-badge"><i class="bi bi-geo-alt"></i> ${escapeHtml(country)}</span>
                        </a>
                        <div class="np-card-body">
                            <div class="np-meta">
                                <span class="np-category" data-category="${escapeHtml(category)}">${escapeHtml(category)}</span>
                                <time datetime="${escapeHtml(article.published_date || '')}" title="${escapeHtml(formatFullDate(article.published_date))}">${escapeHtml(formatRelativeTime(article.published_date))}</time>
                            </div>
                            <h3 class="np-card-title">
                                <a href="${escapeHtml(articleUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(title)}</a>
                            </h3>
                            <p class="np-card-summary">${escapeHtml(summary)}</p>
                            <div class="np-card-footer">
                                ${summaryLink}
                                <a href="${escapeHtml(articleUrl)}" target="_blank" rel="noopener noreferrer" class="np-btn-ghost">
                                    Read original <i class="bi bi-box-arrow-up-right ms-1"></i>
                                </a>
                            </div>
                        </div>
                    </div>
                </article>
            `;
        }

        function skeletonCards(count) {
            let html = '';
            for (let i = 0; i < count; i++) {
                html += `
                    <div class="col-12 col-md-6 col-xl-4" aria-hidden="true">
                        <div class="np-card news-card h-100 np-skeleton-card">
                            <div class="np-skeleton np-skeleton--media mb-3"></div>
                            <div class="np-skeleton np-skeleton--line" style="width: 35%;"></div>
                            <div class="np-skeleton np-skeleton--line" style="width: 86%; height: 1.2rem;"></div>
                            <div class="np-skeleton np-skeleton--line" style="width: 64%;"></div>
                            <div class="np-skeleton np-skeleton--line" style="width: 92%;"></div>
                            <div class="np-skeleton np-skeleton--line" style="width: 48%;"></div>
                        </div>
                    </div>
                `;
            }
            return html;
        }

        function setLoading(isLoading) {
            if (loadingStatus) loadingStatus.hidden = !isLoading;
            grid.setAttribute('aria-busy', isLoading ? 'true' : 'false');
            if (isLoading) {
                if (emptyState) emptyState.hidden = true;
                if (paginationNav) paginationNav.hidden = true;
                grid.innerHTML = skeletonCards(Math.min(state.limit, 6));
            }
        }

        function renderNews(articles) {
            if (!articles || articles.length === 0) {
                grid.innerHTML = '';
                if (emptyState) emptyState.hidden = false;
                return;
            }
            grid.innerHTML = articles.map(articleCard).join('');
            if (emptyState) emptyState.hidden = true;
        }

        function renderError(message) {
            grid.innerHTML = `
                <div class="col-12">
                    <div class="np-error-state">
                        <div class="np-empty-icon"><i class="bi bi-wifi-off"></i></div>
                        <h3 class="np-empty-title">We couldn't load the newsroom</h3>
                        <p class="np-empty-text">${escapeHtml(message || 'Please check your connection and try again.')}</p>
                        <button type="button" class="btn np-btn-primary" id="retryLoadBtn">
                            <i class="bi bi-arrow-clockwise me-1"></i>Try again
                        </button>
                    </div>
                </div>
            `;
            if (emptyState) emptyState.hidden = true;
            if (paginationNav) paginationNav.hidden = true;
            const retryBtn = byId('retryLoadBtn');
            if (retryBtn) retryBtn.addEventListener('click', function () { loadNews(); });
        }

        function updateCounter() {
            if (!newsCounter) return;
            const total = state.totalItems || 0;
            newsCounter.textContent = `${total} article${total === 1 ? '' : 's'}`;
        }

        function updateStats(stats) {
            if (!stats) return;
            const articlesEl = byId('statArticles');
            const sourcesEl = byId('statSources');
            const countriesEl = byId('statCountries');
            if (articlesEl && stats.total_articles != null) articlesEl.textContent = Number(stats.total_articles).toLocaleString();
            if (sourcesEl && stats.total_sources != null) sourcesEl.textContent = Number(stats.total_sources).toLocaleString();
            if (countriesEl && stats.total_countries != null) countriesEl.textContent = Number(stats.total_countries).toLocaleString();
        }

        function renderSourceOptions() {
            if (!sourceSelect) return;
            const current = state.source || 'all';
            let html = '<option value="all">All publishers</option>';
            state.sources.forEach(function (src) {
                if (!src || !src.name) return;
                html += `<option value="${escapeHtml(src.name)}">${escapeHtml(src.name)} (${Number(src.count) || 0})</option>`;
            });
            sourceSelect.innerHTML = html;
            const exists = Array.prototype.some.call(sourceSelect.options, function (opt) {
                return opt.value === current;
            });
            if (exists) {
                sourceSelect.value = current;
            } else {
                state.source = 'all';
                sourceSelect.value = 'all';
            }
        }

        function buildPageList(current, total) {
            const pages = [];
            if (total <= 7) {
                for (let i = 1; i <= total; i++) pages.push(i);
                return pages;
            }
            pages.push(1);
            let start = Math.max(2, current - 1);
            let end = Math.min(total - 1, current + 1);
            if (current <= 3) {
                start = 2;
                end = 4;
            }
            if (current >= total - 2) {
                start = total - 3;
                end = total - 1;
            }
            if (start > 2) pages.push('...');
            for (let i = start; i <= end; i++) pages.push(i);
            if (end < total - 1) pages.push('...');
            pages.push(total);
            return pages;
        }

        function renderPagination() {
            if (!paginationNav || !paginationList) return;
            const total = state.totalPages || 0;
            if (total <= 1) {
                paginationNav.hidden = true;
                paginationList.innerHTML = '';
                return;
            }
            paginationNav.hidden = false;
            const current = Math.min(Math.max(1, state.page), total);
            let html = `
                <li class="page-item ${current <= 1 ? 'disabled' : ''}">
                    <button type="button" class="page-link" data-page="${current - 1}" aria-label="Previous page" ${current <= 1 ? 'disabled' : ''}>
                        <i class="bi bi-chevron-left"></i>
                    </button>
                </li>
            `;
            buildPageList(current, total).forEach(function (page) {
                if (page === '...') {
                    html += '<li class="page-item np-ellipsis disabled"><span class="page-link">&hellip;</span></li>';
                } else {
                    const isActive = page === current;
                    html += `
                        <li class="page-item ${isActive ? 'active' : ''}">
                            <button type="button" class="page-link" data-page="${page}" ${isActive ? 'aria-current="page"' : ''}>${page}</button>
                        </li>
                    `;
                }
            });
            html += `
                <li class="page-item ${current >= total ? 'disabled' : ''}">
                    <button type="button" class="page-link" data-page="${current + 1}" aria-label="Next page" ${current >= total ? 'disabled' : ''}>
                        <i class="bi bi-chevron-right"></i>
                    </button>
                </li>
            `;
            paginationList.innerHTML = html;
        }

        function updateChips() {
            if (!categoryChips) return;
            categoryChips.querySelectorAll('.np-chip').forEach(function (chip) {
                const isActive = (chip.dataset.category || 'all') === state.category;
                chip.classList.toggle('is-active', isActive);
                chip.setAttribute('aria-pressed', isActive ? 'true' : 'false');
            });
        }

        function applyStateToControls() {
            if (searchInput) searchInput.value = state.search;
            if (clearSearchBtn) clearSearchBtn.hidden = !state.search;
            if (countrySelect) countrySelect.value = state.country;
            if (sortSelect) sortSelect.value = state.sort;
            if (sourceSelect) {
                const exists = Array.prototype.some.call(sourceSelect.options, function (opt) {
                    return opt.value === state.source;
                });
                if (exists) {
                    sourceSelect.value = state.source;
                } else {
                    state.source = 'all';
                    sourceSelect.value = 'all';
                }
            }
            updateChips();
        }

        // -----------------------------------------------------------------
        // Data loading
        // -----------------------------------------------------------------
        async function loadNews() {
            const seq = ++requestSeq;
            if (controller) controller.abort();
            controller = new AbortController();
            setLoading(true);

            const params = new URLSearchParams();
            params.set('page', String(state.page));
            params.set('limit', String(state.limit));
            if (state.source !== 'all') params.set('source', state.source);
            if (state.country !== 'all') params.set('country', state.country);
            if (state.category !== 'all') params.set('category', state.category);
            if (state.search) params.set('search', state.search);
            params.set('sort', state.sort);

            try {
                const response = await fetch(`${API.news}?${params.toString()}`, {
                    signal: controller.signal,
                    headers: { 'Accept': 'application/json' }
                });
                let data = null;
                try {
                    data = await response.json();
                } catch (err) { /* handled below */ }

                if (!response.ok || !data || !data.success) {
                    throw new Error((data && data.error) || `Request failed (${response.status})`);
                }
                if (seq !== requestSeq) return;

                state.articles = Array.isArray(data.news) ? data.news : [];
                state.totalItems = Number(data.total_items) || 0;
                state.totalPages = Number(data.total_pages) || 0;
                if (state.totalPages > 0 && state.page > state.totalPages) {
                    state.page = state.totalPages;
                }

                renderNews(state.articles);
                renderPagination();
                updateCounter();
                syncUrl();
            } catch (err) {
                if (err && err.name === 'AbortError') return;
                if (seq !== requestSeq) return;
                renderError(err && err.message);
            } finally {
                if (seq === requestSeq) setLoading(false);
            }
        }

        async function loadSourcesList() {
            try {
                const response = await fetch(API.sources, { headers: { 'Accept': 'application/json' } });
                const data = await response.json();
                if (data && data.success && Array.isArray(data.sources)) {
                    state.sources = data.sources;
                    renderSourceOptions();
                    applyStateToControls();
                }
            } catch (err) {
                console.warn('Unable to refresh publishers list:', err);
            }
        }

        async function refreshStats() {
            try {
                const response = await fetch(API.stats, { headers: { 'Accept': 'application/json' } });
                const data = await response.json();
                if (data && data.success && data.stats) updateStats(data.stats);
            } catch (err) {
                console.warn('Unable to refresh dashboard stats:', err);
            }
        }

        // -----------------------------------------------------------------
        // Markets snapshot
        // -----------------------------------------------------------------
        function renderFinancials(data) {
            const banks = Array.isArray(data.financials) ? data.financials : [];
            const summary = data.summary || {};
            const summaryEl = byId('financialSummary');
            const updatedEl = byId('financialsUpdatedAt');

            if (summaryEl) {
                const totalInstitutions = Number(summary.total_institutions) || banks.length;
                const avgChange = Number(summary.avg_change_pct) || 0;
                const avgCet1 = Number(summary.avg_cet1_ratio_pct) || 0;
                const gainers = Number(summary.gainers_count) || 0;
                summaryEl.innerHTML = `
                    <div class="np-fin-tile">
                        <span class="np-fin-tile-label">Institutions</span>
                        <span class="np-fin-tile-value">${escapeHtml(totalInstitutions)}</span>
                    </div>
                    <div class="np-fin-tile">
                        <span class="np-fin-tile-label">Avg daily move</span>
                        <span class="np-fin-tile-value" style="color: ${avgChange >= 0 ? 'var(--np-success)' : 'var(--np-danger)'}">
                            ${avgChange >= 0 ? '+' : ''}${escapeHtml(avgChange.toFixed(2))}%
                        </span>
                    </div>
                    <div class="np-fin-tile">
                        <span class="np-fin-tile-label">Gainers</span>
                        <span class="np-fin-tile-value">${escapeHtml(gainers)} <span class="fs-6 fw-normal" style="color: var(--np-muted);">of ${escapeHtml(totalInstitutions)}</span></span>
                    </div>
                    <div class="np-fin-tile">
                        <span class="np-fin-tile-label">Avg CET1 ratio</span>
                        <span class="np-fin-tile-value">${escapeHtml(avgCet1.toFixed(2))}%</span>
                    </div>
                `;
            }

            if (banks.length === 0) {
                const finGrid = byId('financialsGrid');
                if (finGrid) {
                    finGrid.innerHTML = '<div class="np-fin-error">No banking institutions are tracked for this region.</div>';
                }
                return;
            }

            const finGrid = byId('financialsGrid');
            if (!finGrid) return;

            finGrid.innerHTML = banks.map(function (bank) {
                const change = Number(bank.change_pct) || 0;
                const isPositive = change >= 0;
                const changeHtml = isPositive
                    ? `<span class="np-change np-change--up"><i class="bi bi-caret-up-fill"></i>+${escapeHtml(change.toFixed(2))}%</span>`
                    : `<span class="np-change np-change--down"><i class="bi bi-caret-down-fill"></i>${escapeHtml(change.toFixed(2))}%</span>`;
                const isBullish = bank.status === 'Bullish' || busyStatus(bank.status);
                const price = Number(bank.price) || 0;
                const iconClass = String(bank.logo_icon || 'bi-bank').replace(/[^a-zA-Z0-9-]/g, '');
                return `
                    <div class="col-12 col-md-6 col-xl-4">
                        <div class="np-card np-bank-card h-100">
                            <div class="d-flex align-items-start justify-content-between gap-2 mb-3">
                                <div class="d-flex align-items-center gap-3">
                                    <span class="np-bank-icon"><i class="bi ${iconClass}"></i></span>
                                    <div>
                                        <div class="np-bank-name">${escapeHtml(bank.name)}</div>
                                        <span class="np-ticker">${escapeHtml(bank.symbol)}</span>
                                    </div>
                                </div>
                                ${changeHtml}
                            </div>
                            <div class="d-flex align-items-baseline gap-2 mb-3">
                                <span class="np-bank-price">$${escapeHtml(price.toFixed(2))}</span>
                                <span class="np-status-pill ${isBullish ? 'np-status-pill--bull' : ''}">${escapeHtml(bank.status || 'Neutral')}</span>
                            </div>
                            <div class="np-bank-metrics">
                                <div><span>Market cap</span><strong>${escapeHtml(bank.market_cap)}</strong></div>
                                <div><span>CET1 ratio</span><strong>${escapeHtml(bank.cet1_ratio)}</strong></div>
                                <div><span>Total assets</span><strong>${escapeHtml(bank.total_assets)}</strong></div>
                                <div><span>Net income</span><strong>${escapeHtml(bank.net_income)}</strong></div>
                            </div>
                        </div>
                    </div>
                `;
            }).join('');

            if (updatedEl) {
                updatedEl.textContent = `${data.country_name || 'Global'} · ${data.updated_at || ''}`;
            }
        }

        function busyStatus(status) {
            const text = String(status || '').toLowerCase();
            return text.indexOf('buy') !== -1;
        }

        async function loadFinancials(showNotice) {
            const finGrid = byId('financialsGrid');
            if (!finGrid) return;
            if (showNotice) showToast('Refreshing banking snapshot…', 'info');

            try {
                const response = await fetch(`${API.financials}?country=${encodeURIComponent(state.country)}`, {
                    headers: { 'Accept': 'application/json' }
                });
                let data = null;
                try {
                    data = await response.json();
                } catch (err) { /* handled below */ }
                if (!response.ok || !data || !data.success) {
                    throw new Error('Financial data unavailable');
                }
                renderFinancials(data);
            } catch (err) {
                finGrid.innerHTML = '<div class="np-fin-error"><i class="bi bi-graph-down-arrow me-2"></i>Market snapshot is unavailable right now.</div>';
                const summaryEl = byId('financialSummary');
                if (summaryEl) summaryEl.innerHTML = '';
                const updatedEl = byId('financialsUpdatedAt');
                if (updatedEl) updatedEl.textContent = '';
            }
        }

        // -----------------------------------------------------------------
        // Filter interactions
        // -----------------------------------------------------------------
        function triggerSearch() {
            clearTimeout(searchTimer);
            state.search = searchInput ? searchInput.value.trim() : '';
            state.page = 1;
            loadNews();
        }

        function resetFilters(announce) {
            clearTimeout(searchTimer);
            state.page = 1;
            state.source = 'all';
            state.country = 'all';
            state.category = 'all';
            state.search = '';
            state.sort = 'newest';
            applyStateToControls();
            loadNews();
            loadFinancials();
            if (announce !== false) showToast('Filters cleared. Showing every story.', 'info');
        }

        if (searchInput) {
            searchInput.addEventListener('input', function () {
                if (clearSearchBtn) clearSearchBtn.hidden = searchInput.value.length === 0;
                clearTimeout(searchTimer);
                searchTimer = setTimeout(triggerSearch, 350);
            });
            searchInput.addEventListener('keydown', function (event) {
                if (event.key === 'Enter') {
                    event.preventDefault();
                    triggerSearch();
                } else if (event.key === 'Escape') {
                    searchInput.value = '';
                    if (clearSearchBtn) clearSearchBtn.hidden = true;
                    triggerSearch();
                }
            });
        }

        if (searchForm) {
            searchForm.addEventListener('submit', function (event) {
                event.preventDefault();
                triggerSearch();
            });
        }

        if (clearSearchBtn) {
            clearSearchBtn.addEventListener('click', function () {
                if (searchInput) {
                    searchInput.value = '';
                    searchInput.focus();
                }
                clearSearchBtn.hidden = true;
                triggerSearch();
            });
        }

        if (countrySelect) {
            countrySelect.addEventListener('change', function (event) {
                state.country = event.target.value;
                state.page = 1;
                loadNews();
                loadFinancials();
            });
        }

        if (sourceSelect) {
            sourceSelect.addEventListener('change', function (event) {
                state.source = event.target.value;
                state.page = 1;
                loadNews();
            });
        }

        if (sortSelect) {
            sortSelect.addEventListener('change', function (event) {
                state.sort = event.target.value;
                state.page = 1;
                loadNews();
            });
        }

        if (resetFiltersBtn) {
            resetFiltersBtn.addEventListener('click', function () { resetFilters(true); });
        }
        if (emptyStateResetBtn) {
            emptyStateResetBtn.addEventListener('click', function () { resetFilters(true); });
        }

        if (categoryChips) {
            categoryChips.addEventListener('click', function (event) {
                const chip = event.target.closest('.np-chip');
                if (!chip) return;
                const category = chip.dataset.category || 'all';
                if (category === state.category) return;
                state.category = category;
                state.page = 1;
                updateChips();
                loadNews();
            });
        }

        if (paginationList) {
            paginationList.addEventListener('click', function (event) {
                const btn = event.target.closest('button[data-page]');
                if (!btn || btn.disabled) return;
                const target = parseInt(btn.dataset.page, 10);
                if (!Number.isFinite(target) || target < 1 || target > state.totalPages || target === state.page) return;
                state.page = target;
                loadNews();
                const section = byId('top-stories');
                if (section) {
                    section.scrollIntoView({
                        behavior: prefersReducedMotion() ? 'auto' : 'smooth',
                        block: 'start'
                    });
                }
            });
        }

        const refreshFinancialsBtn = byId('refreshFinancialsBtn');
        if (refreshFinancialsBtn) {
            refreshFinancialsBtn.addEventListener('click', function () {
                loadFinancials(true);
            });
        }

        // Scrape from empty state triggers the shared header button logic.
        function triggerScrapeFromEmptyState() {
            const headerBtn = byId('scrapeBtn');
            if (headerBtn) headerBtn.click();
        }
        if (emptyStateScrapeBtn) {
            emptyStateScrapeBtn.addEventListener('click', triggerScrapeFromEmptyState);
        }

        // -----------------------------------------------------------------
        // Initial hydration
        // -----------------------------------------------------------------
        const urlState = readUrlState();

        if (initialData) {
            if (Array.isArray(initialData.sources)) state.sources = initialData.sources;
            state.limit = Number(initialData.limit) || state.limit;
            state.totalItems = Number(initialData.total_items) || 0;
            state.totalPages = Number(initialData.total_pages) || 0;
            state.articles = Array.isArray(initialData.news) ? initialData.news : [];
            if (initialData.stats) updateStats(initialData.stats);
            renderSourceOptions();
        }

        if (urlState.hasAny) {
            state.page = urlState.page;
            state.source = urlState.source;
            state.country = urlState.country;
            state.category = urlState.category;
            state.search = urlState.search;
            state.sort = urlState.sort;
            applyStateToControls();
            loadNews();
        } else if (initialData) {
            renderNews(state.articles);
            renderPagination();
            updateCounter();
            applyStateToControls();
        } else {
            updateCounter();
            loadNews();
        }

        loadFinancials();

        return {
            refreshAfterScrape: async function () {
                state.page = 1;
                await Promise.allSettled([loadSourcesList(), refreshStats()]);
                await loadNews();
                loadFinancials();
            }
        };
    }

    // ---------------------------------------------------------------------
    // Bootstrap
    // ---------------------------------------------------------------------
    document.addEventListener('DOMContentLoaded', function () {
        initTheme();
        const showToast = createToast();
        let dashboard = null;

        initScrapeButton(showToast, function () {
            if (dashboard && typeof dashboard.refreshAfterScrape === 'function') {
                dashboard.refreshAfterScrape();
            }
        });

        dashboard = initDashboard(showToast);
    });
})();
