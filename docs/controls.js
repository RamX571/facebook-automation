import { avatar } from "./photos.js";

"use strict";

(() => {
  const REPO_OWNER = "RamX571";
  const REPO_NAME = "facebook-automation";
  const GITHUB_API = "https://api.github.com";

  const DATA_FILES = {
    stats: "./data/page_stats.json",
    history: "./data/stats_history.json",
    feed: "./data/dashboard_feed.json",
  };
  const REPO_PATHS = {
    stats: "state/page_stats.json",
    history: "docs/data/stats_history.json",
    feed: "docs/data/dashboard_feed.json",
  };

  const TOKEN_KEY = "fb_auto_gh_pat_v1";
  const CACHE_KEY = "fb_auto_dash_cache_v2";
  const TZ_KEY = "fb_auto_tz_v1";
  const EM_DASH = "\u2014";
  const VIEWS = ["overview", "pages", "queue", "activity"];
  const QUEUE_PAGE_SIZE = 30;

  const state = {
    view: "overview",
    tz: readLocal(TZ_KEY, "Asia/Kolkata"),
    token: readStoredToken(),
    user: null,
    stats: null,
    history: [],
    feed: null,
    pages: [],
    sourceMode: "loading", // "public" | "github" | "cached" | "error"
    chartMode: "pipeline",
    pageFilter: "all",
    pageSort: "slot",
    pageQuery: "",
    queueScope: "upcoming",
    queuePage: "all",
    queueQuery: "",
    queueLimit: QUEUE_PAGE_SIZE,
    activityFilter: "all",
    drawerSlot: null,
    lastFocused: null,
    refreshing: false,
    relativeTimer: null,
  };

  const el = {
    sourcePill: document.getElementById("data-source-pill"),
    tzSelect: document.getElementById("tz-select"),
    refreshBtn: document.getElementById("refresh-btn"),
    authBtn: document.getElementById("auth-btn"),
    authBtnLabel: document.getElementById("auth-btn-label"),
    banner: document.getElementById("status-banner"),
    bannerTitle: document.getElementById("banner-title"),
    bannerMessage: document.getElementById("banner-message"),
    bannerLink: document.getElementById("banner-link"),
    bannerRetryBtn: document.getElementById("banner-retry-btn"),
    bannerDismissBtn: document.getElementById("banner-dismiss-btn"),

    lastUpdated: document.getElementById("last-updated"),
    exportCsvBtn: document.getElementById("export-csv-btn"),
    copyJsonBtn: document.getElementById("copy-json-btn"),
    totalPages: document.getElementById("total-pages"),
    totalPagesSub: document.getElementById("total-pages-sub"),
    kpiPagesDelta: document.getElementById("kpi-pages-delta"),
    totalFollowers: document.getElementById("total-followers"),
    totalLikesSub: document.getElementById("total-likes-sub"),
    kpiFollowersDelta: document.getElementById("kpi-followers-delta"),
    totalUploaded: document.getElementById("total-uploaded"),
    totalUploadedSub: document.getElementById("total-uploaded-sub"),
    kpiUploadedDelta: document.getElementById("kpi-uploaded-delta"),
    totalScheduled: document.getElementById("total-scheduled"),
    totalNextPost: document.getElementById("total-next-post"),
    kpiScheduledDelta: document.getElementById("kpi-scheduled-delta"),

    healthLogged: document.getElementById("health-logged"),
    healthCovers: document.getElementById("health-covers"),
    healthFirstComments: document.getElementById("health-first-comments"),
    healthReplies: document.getElementById("health-replies"),

    chartSubtitle: document.getElementById("chart-subtitle"),
    chartContainer: document.getElementById("chart-container"),
    chartLegend: document.getElementById("chart-legend"),
    upnextSubtitle: document.getElementById("upnext-subtitle"),
    upnextList: document.getElementById("upnext-list"),
    portfolioList: document.getElementById("portfolio-list"),
    gotoQueueBtn: document.getElementById("goto-queue-btn"),
    gotoPagesBtn: document.getElementById("goto-pages-btn"),

    pagesCountNote: document.getElementById("pages-count-note"),
    pagesSearch: document.getElementById("pages-search"),
    pagesSort: document.getElementById("pages-sort"),
    pagesGrid: document.getElementById("pages-grid"),

    queueSubtitle: document.getElementById("queue-subtitle"),
    queueExportBtn: document.getElementById("queue-export-btn"),
    queueSearch: document.getElementById("queue-search"),
    queuePageFilter: document.getElementById("queue-page-filter"),
    queueContainer: document.getElementById("queue-container"),
    queueMoreWrap: document.getElementById("queue-more-wrap"),
    queueMoreBtn: document.getElementById("queue-more-btn"),

    actRepliesTotal: document.getElementById("act-replies-total"),
    actFirstTotal: document.getElementById("act-first-total"),
    actApiVersion: document.getElementById("act-api-version"),
    footerApi: document.getElementById("footer-api"),
    engagementBars: document.getElementById("engagement-bars"),
    activityList: document.getElementById("activity-list"),

    drawer: document.getElementById("page-drawer"),
    drawerMonogram: document.getElementById("drawer-monogram"),
    drawerTitle: document.getElementById("drawer-title"),
    drawerSub: document.getElementById("drawer-sub"),
    drawerCloseBtn: document.getElementById("drawer-close-btn"),
    drawerBody: document.getElementById("drawer-body"),

    modal: document.getElementById("signin-modal"),
    modalCloseBtn: document.getElementById("modal-close-btn"),
    modalCancelBtn: document.getElementById("modal-cancel-btn"),
    modalSubmitBtn: document.getElementById("modal-submit-btn"),
    modalError: document.getElementById("modal-error"),
    modalSignedInBox: document.getElementById("modal-signedin-box"),
    modalSignOutBtn: document.getElementById("modal-signout-btn"),
    userAvatar: document.getElementById("user-avatar"),
    userLogin: document.getElementById("user-login"),
    signinForm: document.getElementById("signin-form"),
    tokenInput: document.getElementById("token-input"),
    toggleTokenBtn: document.getElementById("toggle-token-btn"),
    rememberCheckbox: document.getElementById("remember-checkbox"),

    toastRegion: document.getElementById("toast-region"),
  };

  /* ----------------------------------------------------------------------
     Storage & safe helpers
     ---------------------------------------------------------------------- */
  function readLocal(key, fallback) {
    try {
      const val = localStorage.getItem(key);
      return val || fallback;
    } catch {
      return fallback;
    }
  }

  function writeLocal(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Ignore storage errors (private mode / quota).
    }
  }

  function readStoredToken() {
    try {
      return sessionStorage.getItem(TOKEN_KEY) || localStorage.getItem(TOKEN_KEY) || null;
    } catch {
      return null;
    }
  }

  function saveStoredToken(token, remember) {
    clearStoredToken();
    try {
      (remember ? localStorage : sessionStorage).setItem(TOKEN_KEY, token);
    } catch {
      // Keep in memory only.
    }
  }

  function clearStoredToken() {
    try {
      sessionStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(TOKEN_KEY);
    } catch {
      // Ignore.
    }
  }

  function isFiniteNum(v) {
    return typeof v === "number" && Number.isFinite(v);
  }

  function fmtNum(v) {
    if (!isFiniteNum(v)) return EM_DASH;
    return new Intl.NumberFormat("en-US").format(v);
  }

  function sanitizeUrl(raw) {
    if (!raw || typeof raw !== "string") return null;
    try {
      const u = new URL(raw);
      return u.protocol === "https:" || u.protocol === "http:" ? u.toString() : null;
    } catch {
      return null;
    }
  }

  function cleanText(raw) {
    return String(raw || "")
      .replace(/`/g, "")
      .replace(/\*{1,2}([^*\n]+)\*{1,2}/g, "$1")
      .replace(/\s+/g, " ")
      .trim();
  }

  function pageLogo(page, container = node("div")) {
    container.className = "page-monogram";
    container.setAttribute("aria-hidden", "true");
    container.replaceChildren(avatar({ id: page.page_id, name: page.name }));
    return container;
  }

  function slotClass(slot) {
    return /^page[1-5]$/.test(slot || "") ? `slot-${slot}` : "";
  }

  function node(tag, cls, text) {
    const elNode = document.createElement(tag);
    if (cls) elNode.className = cls;
    if (text !== undefined && text !== null) elNode.textContent = String(text);
    return elNode;
  }

  function showToast(message, kind = "ok") {
    const t = node("div", `toast is-${kind}`, message);
    el.toastRegion.append(t);
    setTimeout(() => t.remove(), 3000);
  }

  function decodeBase64Utf8(b64) {
    const binary = atob(String(b64 || "").replace(/\s+/g, ""));
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) bytes[i] = binary.charCodeAt(i);
    return new TextDecoder("utf-8").decode(bytes);
  }

  /* ----------------------------------------------------------------------
     Timezone formatting (IST / EST / Browser Local)
     ---------------------------------------------------------------------- */
  function resolvedTz() {
    if (state.tz === "local") {
      try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      } catch {
        return "UTC";
      }
    }
    return state.tz;
  }

  function tzShortLabel() {
    if (state.tz === "Asia/Kolkata") return "IST";
    if (state.tz === "America/New_York") return "EST/EDT";
    return "Local";
  }

  function fmtDateTime(input, opts = {}) {
    if (!input) return null;
    const d = typeof input === "number" ? new Date(input * 1000) : new Date(input);
    if (Number.isNaN(d.getTime())) return null;
    return new Intl.DateTimeFormat("en-US", {
      timeZone: resolvedTz(),
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
      ...opts,
    }).format(d);
  }

  function fmtTimeOnly(input) {
    if (!input) return EM_DASH;
    const d = typeof input === "number" ? new Date(input * 1000) : new Date(input);
    if (Number.isNaN(d.getTime())) return EM_DASH;
    return new Intl.DateTimeFormat("en-US", {
      timeZone: resolvedTz(),
      hour: "2-digit",
      minute: "2-digit",
    }).format(d);
  }

  function dayKey(unixSec) {
    const d = new Date(unixSec * 1000);
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: resolvedTz(),
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(d);
  }

  function fmtDayHeading(unixSec) {
    const tz = resolvedTz();
    const d = new Date(unixSec * 1000);
    const nowSec = Math.floor(Date.now() / 1000);
    const todayKey = dayKey(nowSec);
    const tomorrowKey = dayKey(nowSec + 86400);
    const key = dayKey(unixSec);
    const base = new Intl.DateTimeFormat("en-US", {
      timeZone: tz,
      weekday: "short",
      month: "short",
      day: "numeric",
    }).format(d);
    if (key === todayKey) return `Today · ${base}`;
    if (key === tomorrowKey) return `Tomorrow · ${base}`;
    return base;
  }

  function fmtRelative(input) {
    if (!input) return null;
    const ms = typeof input === "number" ? input * 1000 : new Date(input).getTime();
    if (Number.isNaN(ms)) return null;
    const diff = ms - Date.now();
    const absMin = Math.round(Math.abs(diff) / 60000);
    if (absMin < 1) return diff >= 0 ? "now" : "just now";
    if (absMin < 60) return diff >= 0 ? `in ${absMin}m` : `${absMin}m ago`;
    const hours = Math.floor(absMin / 60);
    const mins = absMin % 60;
    if (hours < 24) return diff >= 0 ? `in ${hours}h${mins ? ` ${mins}m` : ""}` : `${hours}h ago`;
    const days = Math.floor(hours / 24);
    const remH = hours % 24;
    return diff >= 0 ? `in ${days}d${remH ? ` ${remH}h` : ""}` : `${days}d ago`;
  }

  // Convert an IST "HH:MM" slot string into active timezone display
  function formatIstSlot(hhmm) {
    if (!/^\d{1,2}:\d{2}$/.test(String(hhmm || ""))) return String(hhmm || "");
    if (state.tz === "Asia/Kolkata") return `${hhmm} IST`;
    const [h, m] = hhmm.split(":").map(Number);
    const now = new Date();
    const istDateStr = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(now);
    const ref = new Date(`${istDateStr}T${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:00+05:30`);
    if (Number.isNaN(ref.getTime())) return `${hhmm} IST`;
    return `${fmtTimeOnly(ref.getTime() / 1000)} ${tzShortLabel()}`;
  }

  /* ----------------------------------------------------------------------
     Data loading (public static JSON first -> optional GitHub API -> SWR cache)
     ---------------------------------------------------------------------- */
  async function fetchJsonStatic(url, bustCache) {
    const target = bustCache ? `${url}?_=${Date.now()}` : url;
    const resp = await fetch(target, { cache: bustCache ? "no-store" : "default" });
    if (!resp.ok) {
      const err = new Error(`HTTP ${resp.status} for ${url}`);
      err.code = resp.status;
      throw err;
    }
    return resp.json();
  }

  async function githubFetch(path, token) {
    const resp = await fetch(`${GITHUB_API}${path}`, {
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "X-GitHub-Api-Version": "2022-11-28",
      },
      cache: "no-store",
    });
    if (resp.status === 401) {
      const err = new Error("GitHub token is invalid or expired.");
      err.code = 401;
      throw err;
    }
    if (resp.status === 403) {
      const err = new Error("GitHub API access denied or rate limited.");
      err.code = 403;
      throw err;
    }
    if (!resp.ok) {
      const err = new Error(`GitHub API HTTP ${resp.status}`);
      err.code = resp.status;
      throw err;
    }
    return resp.json();
  }

  async function fetchRepoJson(repoPath, token) {
    const data = await githubFetch(`/repos/${REPO_OWNER}/${REPO_NAME}/contents/${repoPath}`, token);
    if (!data || typeof data.content !== "string") throw new Error(`Missing content in ${repoPath}`);
    return JSON.parse(decodeBase64Utf8(data.content));
  }

  function mergePages(stats, feed) {
    const metaList = Array.isArray(feed?.pages_meta) ? feed.pages_meta : [];
    const statList = Array.isArray(stats?.pages) ? stats.pages : [];
    const hasStatsPages = Array.isArray(stats?.pages);
    const metaBySlot = new Map(metaList.map((m) => [m.slot, m]));
    const statBySlot = new Map(statList.map((s) => [s.slot, s]));
    const slots = [...new Set((hasStatsPages ? statList : metaList).map((m) => m.slot).filter(Boolean))];

    return slots.map((slot) => {
      const m = metaBySlot.get(slot) || {};
      const s = statBySlot.get(slot) || {};
      return {
        slot,
        name: (s.name || m.name || slot).trim(),
        page_id: s.page_id || m.page_id || null,
        enabled: typeof s.enabled === "boolean" ? s.enabled : Boolean(m.enabled ?? true),
        status: s.status || "missing",
        username: s.username || null,
        category: s.category || null,
        page_url: s.page_url || m.page_url || null,
        followers_count: isFiniteNum(s.followers_count) ? s.followers_count : null,
        likes_count: isFiniteNum(s.likes_count) ? s.likes_count : null,
        videos_uploaded: isFiniteNum(s.videos_uploaded) ? s.videos_uploaded : null,
        videos_scheduled: isFiniteNum(s.videos_scheduled) ? s.videos_scheduled : null,
        next_post_at: s.next_post_at || null,
        schedule_times: Array.isArray(s.schedule_times) && s.schedule_times.length ? s.schedule_times : (m.schedule_times || []),
        schedule_times_note: m.schedule_times_note || "",
        error: s.error || null,
      };
    });
  }

  function saveCache(payload) {
    writeLocal(CACHE_KEY, JSON.stringify({ saved_at: new Date().toISOString(), ...payload }));
  }

  function readCache() {
    try {
      const raw = localStorage.getItem(CACHE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch {
      return null;
    }
  }

  function applyData({ stats, history, feed, mode }) {
    state.stats = stats || null;
    state.history = Array.isArray(history?.points) ? history.points : [];
    state.feed = feed || null;
    state.pages = mergePages(stats, feed);
    state.sourceMode = mode;

    syncQueuePageSelect();
    updateSourcePill();
    renderAll();
    startRelativeTimer();
  }

  async function loadAll(bustCache = false) {
    if (state.refreshing) return;
    state.refreshing = true;
    el.refreshBtn.classList.add("is-spinning");
    hideBanner();

    try {
      let stats = null;
      let history = null;
      let feed = null;
      let mode = "public";

      if (state.token) {
        const [sRes, hRes, fRes] = await Promise.allSettled([
          fetchRepoJson(REPO_PATHS.stats, state.token),
          fetchRepoJson(REPO_PATHS.history, state.token),
          fetchRepoJson(REPO_PATHS.feed, state.token),
        ]);
        for (const r of [sRes, hRes, fRes]) {
          if (r.status === "rejected" && r.reason?.code === 401) throw r.reason;
        }
        if (sRes.status === "fulfilled") stats = sRes.value;
        if (hRes.status === "fulfilled") history = hRes.value;
        if (fRes.status === "fulfilled") feed = fRes.value;
        mode = "github";
      }

      if (!stats) {
        const [sRes, hRes, fRes] = await Promise.allSettled([
          fetchJsonStatic(DATA_FILES.stats, bustCache),
          fetchJsonStatic(DATA_FILES.history, bustCache),
          fetchJsonStatic(DATA_FILES.feed, bustCache),
        ]);
        if (sRes.status === "fulfilled") {
          stats = sRes.value;
          history = hRes.status === "fulfilled" ? hRes.value : null;
          feed = fRes.status === "fulfilled" ? fRes.value : null;
          mode = "public";
        } else {
          throw sRes.reason;
        }
      }

      saveCache({ stats, history, feed });
      applyData({ stats, history, feed, mode });

      const brokenPages = state.pages.filter((p) => p.status === "error" || p.status === "partial").length;
      if (brokenPages > 0) {
        showBanner({
          kind: "warn",
          title: `${brokenPages} ${brokenPages === 1 ? "Page has" : "Pages have"} incomplete telemetry`,
          message: "Missing fields show as “—”. Open the Page card or inspect Collect Page Stats in GitHub Actions.",
          showActions: true,
        });
      }
      if (bustCache) showToast("Dashboard synced with latest snapshot", "ok");
    } catch (err) {
      if (err?.code === 401 && state.token) {
        disconnectToken(false);
        showToast("GitHub token expired; switched back to public feed", "error");
        state.refreshing = false;
        el.refreshBtn.classList.remove("is-spinning");
        return loadAll(true);
      }

      const cached = readCache();
      if (cached?.stats) {
        applyData({ stats: cached.stats, history: cached.history, feed: cached.feed, mode: "cached" });
        showBanner({
          kind: "warn",
          title: "Showing cached snapshot",
          message: "Live telemetry couldn’t be reached right now. Retrying automatically when you click Refresh.",
          showRetry: true,
        });
      } else {
        state.sourceMode = "error";
        updateSourcePill();
        showBanner({
          kind: "error",
          title: "Unable to load live metrics",
          message: err?.message || "Connect a read-only GitHub token or verify docs/data/ exists.",
          showRetry: true,
          showActions: true,
        });
      }
    } finally {
      state.refreshing = false;
      el.refreshBtn.classList.remove("is-spinning");
    }
  }

  /* ----------------------------------------------------------------------
     Banner & Header Chrome
     ---------------------------------------------------------------------- */
  function hideBanner() {
    el.banner.classList.add("hidden");
    el.banner.classList.remove("is-error", "is-warn");
    el.bannerLink.classList.add("hidden");
    el.bannerRetryBtn.classList.add("hidden");
  }

  function showBanner({ kind, title, message, showActions = false, showRetry = false }) {
    el.banner.classList.remove("hidden", "is-error", "is-warn");
    el.banner.classList.add(kind === "error" ? "is-error" : "is-warn");
    el.bannerTitle.textContent = title;
    el.bannerMessage.textContent = message;
    el.bannerLink.classList.toggle("hidden", !showActions);
    el.bannerRetryBtn.classList.toggle("hidden", !showRetry);
  }

  function updateSourcePill() {
    el.sourcePill.classList.remove("is-cached", "is-error");
    const rel = state.stats?.generated_at ? fmtRelative(state.stats.generated_at) : null;
    if (state.sourceMode === "github" && state.user) {
      el.sourcePill.textContent = `Live API · @${state.user.login}`;
      el.authBtnLabel.textContent = `@${state.user.login}`;
    } else if (state.sourceMode === "public") {
      el.sourcePill.textContent = rel ? `Live · Synced ${rel}` : "Live · Public feed";
      el.authBtnLabel.textContent = "Connect";
    } else if (state.sourceMode === "cached") {
      el.sourcePill.textContent = rel ? `Cached · ${rel}` : "Offline cache";
      el.sourcePill.classList.add("is-cached");
      el.authBtnLabel.textContent = state.user ? `@${state.user.login}` : "Connect";
    } else if (state.sourceMode === "error") {
      el.sourcePill.textContent = "Offline";
      el.sourcePill.classList.add("is-error");
    } else {
      el.sourcePill.textContent = "Loading live data…";
    }
  }

  function syncQueuePageSelect() {
    const prev = el.queuePageFilter.value || "all";
    el.queuePageFilter.textContent = "";
    const allOpt = node("option", "", "All Pages");
    allOpt.value = "all";
    el.queuePageFilter.append(allOpt);
    for (const p of state.pages) {
      const opt = node("option", "", p.name);
      opt.value = p.slot;
      el.queuePageFilter.append(opt);
    }
    el.queuePageFilter.value = [...el.queuePageFilter.options].some((o) => o.value === prev) ? prev : "all";
    state.queuePage = el.queuePageFilter.value;
  }

  /* ----------------------------------------------------------------------
     Rendering: Overview
     ---------------------------------------------------------------------- */
  function setDeltaBadge(badgeEl, current, previous, suffix = "", positiveGood = true) {
    if (!isFiniteNum(current) || !isFiniteNum(previous) || state.history.length < 2) {
      badgeEl.textContent = "Live";
      badgeEl.className = "delta-badge is-neutral";
      return;
    }
    const diff = current - previous;
    if (diff === 0) {
      badgeEl.textContent = "Steady";
      badgeEl.className = "delta-badge is-neutral";
      return;
    }
    const sign = diff > 0 ? "+" : "";
    badgeEl.textContent = `${sign}${fmtNum(diff)}${suffix}`;
    const isGood = positiveGood ? diff > 0 : diff < 0;
    badgeEl.className = `delta-badge ${isGood ? "is-up" : "is-down"}`;
  }

  function renderOverview() {
    const totals = state.stats?.totals || {};
    const firstPt = state.history.length >= 2 ? state.history[0] : null;
    const apiVer = state.stats?.graph_api_version || state.feed?.graph_api_version || "v27.0";
    el.actApiVersion.textContent = apiVer;
    el.footerApi.textContent = apiVer;

    if (state.stats?.generated_at) {
      el.lastUpdated.textContent = `Updated ${fmtDateTime(state.stats.generated_at)} ${tzShortLabel()} (${fmtRelative(state.stats.generated_at)}) · Auto-syncs every 30 minutes`;
    } else {
      el.lastUpdated.textContent = "Waiting for latest telemetry snapshot.";
    }

    const connected = totals.connected_pages;
    const configured = totals.configured_pages ?? (state.pages.length || null);
    el.totalPages.textContent = isFiniteNum(connected) ? fmtNum(connected) : EM_DASH;
    el.totalPagesSub.textContent = isFiniteNum(configured) ? `of ${fmtNum(configured)} active` : "From Meta Graph API";
    const allOk = isFiniteNum(connected) && configured > 0 && connected === configured;
    el.kpiPagesDelta.textContent = configured === 0 ? "No Pages" : allOk ? "All OK" : "Check";
    el.kpiPagesDelta.className = `delta-badge ${configured === 0 ? "is-neutral" : allOk ? "is-up" : "is-down"}`;

    el.totalFollowers.textContent = fmtNum(totals.followers_count);
    el.totalLikesSub.textContent = `Page likes: ${fmtNum(totals.likes_count)}`;
    setDeltaBadge(el.kpiFollowersDelta, totals.followers_count, firstPt?.followers);

    el.totalUploaded.textContent = fmtNum(totals.videos_uploaded);
    const activeQueuedPages = state.pages.filter((p) => (p.videos_scheduled || 0) > 0).length;
    el.totalUploadedSub.textContent = `Live across ${activeQueuedPages || state.pages.length} Pages`;
    setDeltaBadge(el.kpiUploadedDelta, totals.videos_uploaded, firstPt?.uploaded);

    el.totalScheduled.textContent = fmtNum(totals.videos_scheduled);
    const nextIso = totals.next_post_at;
    const nextRel = fmtRelative(nextIso);
    const nextName = totals.next_post_page?.name || "";
    el.totalNextPost.textContent = nextIso ? `${fmtDateTime(nextIso)} ${tzShortLabel()}` : `Next post: ${EM_DASH}`;
    el.totalNextPost.title = nextName ? `${nextName} · ${fmtDateTime(nextIso)} ${tzShortLabel()}` : "";
    el.kpiScheduledDelta.textContent = nextRel ? nextRel.replace("in ", "") : "Empty";
    el.kpiScheduledDelta.className = `delta-badge ${nextIso ? "is-up" : "is-down"}`;

    const qs = state.feed?.queue_summary || {};
    const eng = state.feed?.engagement || {};
    el.healthLogged.textContent = fmtNum(qs.total_logged);
    if (isFiniteNum(qs.total_logged) && qs.total_logged > 0 && isFiniteNum(qs.thumbnail_uploaded_count)) {
      const pct = Math.round((qs.thumbnail_uploaded_count / qs.total_logged) * 100);
      el.healthCovers.textContent = `${pct}% OK`;
    } else {
      el.healthCovers.textContent = EM_DASH;
    }
    el.healthFirstComments.textContent = fmtNum(eng.first_comments_total);
    el.healthReplies.textContent = fmtNum(eng.replies_total);

    renderChart();
    renderUpNext();
    renderPortfolio();
  }

  function renderChart() {
    el.chartContainer.textContent = "";
    el.chartLegend.textContent = "";

    if (state.chartMode === "share") {
      el.chartSubtitle.textContent = "Published vs scheduled Reels per connected Page";
      const wrap = node("div", "chart-bars-wrap");
      const maxTotal = Math.max(1, ...state.pages.map((p) => (p.videos_uploaded || 0) + (p.videos_scheduled || 0)));
      for (const p of state.pages) {
        const pub = p.videos_uploaded || 0;
        const sched = p.videos_scheduled || 0;
        const total = pub + sched;
        const row = node("div", "stack-bar-row");
        const top = node("div", "stack-bar-top");
        top.append(node("strong", "", p.name), node("span", "stack-bar-meta", `${pub} published · ${sched} scheduled`));
        const track = node("div", "stack-track");
        const segPub = node("div", "stack-seg-pub");
        segPub.style.width = `${(pub / maxTotal) * 100}%`;
        const segSched = node("div", "stack-seg-sched");
        segSched.style.width = `${(sched / maxTotal) * 100}%`;
        track.append(segPub, segSched);
        row.append(top, track);
        wrap.append(row);
      }
      el.chartContainer.append(wrap);
      el.chartLegend.append(
        makeLegend("Published Reels", "#ef4444"),
        makeLegend("Scheduled Queue", "#3b82f6"),
      );
      return;
    }

    const pts = state.history;
    el.chartSubtitle.textContent = `${pts.length} real snapshot${pts.length === 1 ? "" : "s"} recorded · Auto-syncs every 30 minutes`;

    if (pts.length === 0) {
      el.chartContainer.append(node("p", "state-text", "No historical snapshots recorded yet."));
      return;
    }

    const isPipeline = state.chartMode === "pipeline";
    const series = isPipeline
      ? [
          { key: "uploaded", label: "Published", color: "#ef4444" },
          { key: "scheduled", label: "Scheduled", color: "#3b82f6" },
        ]
      : [
          { key: "followers", label: "Followers", color: "#3b82f6" },
          { key: "likes", label: "Page Likes", color: "#ef4444" },
        ];

    const W = 760;
    const H = 228;
    const pad = { top: 18, right: 20, bottom: 32, left: 42 };
    const innerW = W - pad.left - pad.right;
    const innerH = H - pad.top - pad.bottom;

    const allVals = pts.flatMap((pt) => series.map((s) => pt[s.key]).filter(isFiniteNum));
    const minVal = allVals.length ? Math.min(...allVals) : 0;
    const maxVal = allVals.length ? Math.max(...allVals) : 10;
    const range = Math.max(4, maxVal - minVal);
    const yMin = Math.max(0, Math.floor(minVal - range * 0.15));
    const yMax = Math.ceil(maxVal + range * 0.15);

    const xOf = (i) => (pts.length === 1 ? pad.left + innerW / 2 : pad.left + (i / (pts.length - 1)) * innerW);
    const yOf = (v) => pad.top + innerH - ((v - yMin) / Math.max(1, yMax - yMin)) * innerH;

    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
    svg.setAttribute("class", "chart-svg");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", isPipeline ? "Published versus scheduled trend chart" : "Followers and likes trend chart");

    // Y gridlines
    const ticks = 4;
    for (let i = 0; i <= ticks; i += 1) {
      const val = Math.round(yMin + ((yMax - yMin) * i) / ticks);
      const y = yOf(val);
      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("x1", String(pad.left));
      line.setAttribute("x2", String(W - pad.right));
      line.setAttribute("y1", String(y));
      line.setAttribute("y2", String(y));
      line.setAttribute("class", "chart-grid-line");
      svg.append(line);

      const lbl = document.createElementNS(svgNS, "text");
      lbl.setAttribute("x", String(pad.left - 8));
      lbl.setAttribute("y", String(y + 4));
      lbl.setAttribute("text-anchor", "end");
      lbl.setAttribute("class", "chart-axis-text");
      lbl.textContent = String(val);
      svg.append(lbl);
    }

    // X axis labels
    pts.forEach((pt, idx) => {
      if (pts.length > 6 && idx !== 0 && idx !== pts.length - 1 && idx % Math.ceil(pts.length / 4) !== 0) return;
      const lbl = document.createElementNS(svgNS, "text");
      lbl.setAttribute("x", String(xOf(idx)));
      lbl.setAttribute("y", String(H - 8));
      lbl.setAttribute("text-anchor", idx === 0 ? "start" : idx === pts.length - 1 ? "end" : "middle");
      lbl.setAttribute("class", "chart-axis-text");
      lbl.textContent = fmtDateTime(pt.t, { month: "short", day: "numeric", hour: "numeric", minute: undefined });
      svg.append(lbl);
    });

    // Series paths & dots
    for (const s of series) {
      const valid = pts.map((pt, idx) => ({ idx, val: pt[s.key] })).filter((d) => isFiniteNum(d.val));
      if (valid.length >= 2) {
        const dPath = valid.map((d, i) => `${i === 0 ? "M" : "L"}${xOf(d.idx).toFixed(1)},${yOf(d.val).toFixed(1)}`).join(" ");
        const path = document.createElementNS(svgNS, "path");
        path.setAttribute("d", dPath);
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", s.color);
        path.setAttribute("stroke-width", "2.6");
        path.setAttribute("stroke-linecap", "round");
        path.setAttribute("stroke-linejoin", "round");
        svg.append(path);
      }
      for (const d of valid) {
        const dot = document.createElementNS(svgNS, "circle");
        dot.setAttribute("cx", String(xOf(d.idx)));
        dot.setAttribute("cy", String(yOf(d.val)));
        dot.setAttribute("r", "4.2");
        dot.setAttribute("fill", "#0b1426");
        dot.setAttribute("stroke", s.color);
        dot.setAttribute("stroke-width", "2.4");
        svg.append(dot);
      }
    }

    // Hover crosshair & tooltip
    const tooltip = node("div", "chart-tooltip hidden");
    const crosshair = document.createElementNS(svgNS, "line");
    crosshair.setAttribute("y1", String(pad.top));
    crosshair.setAttribute("y2", String(H - pad.bottom));
    crosshair.setAttribute("stroke", "rgba(255,255,255,0.28)");
    crosshair.setAttribute("stroke-dasharray", "3 3");
    crosshair.setAttribute("opacity", "0");
    svg.append(crosshair);

    const hit = document.createElementNS(svgNS, "rect");
    hit.setAttribute("x", String(pad.left));
    hit.setAttribute("y", String(pad.top));
    hit.setAttribute("width", String(innerW));
    hit.setAttribute("height", String(innerH));
    hit.setAttribute("fill", "transparent");
    svg.append(hit);

    const showTip = (clientX) => {
      const rect = svg.getBoundingClientRect();
      const relX = ((clientX - rect.left) / Math.max(1, rect.width)) * W;
      const clamped = Math.max(pad.left, Math.min(W - pad.right, relX));
      const idx = pts.length === 1 ? 0 : Math.round(((clamped - pad.left) / innerW) * (pts.length - 1));
      const pt = pts[Math.max(0, Math.min(pts.length - 1, idx))];
      const cx = xOf(idx);
      crosshair.setAttribute("x1", String(cx));
      crosshair.setAttribute("x2", String(cx));
      crosshair.setAttribute("opacity", "1");

      tooltip.textContent = "";
      tooltip.append(node("div", "chart-tooltip-title", `${fmtDateTime(pt.t)} ${tzShortLabel()}`));
      for (const s of series) {
        const row = node("div", "chart-tooltip-row");
        row.append(node("span", "", s.label), node("strong", "", fmtNum(pt[s.key])));
        tooltip.append(row);
      }
      const leftPct = Math.max(18, Math.min(82, (cx / W) * 100));
      tooltip.style.left = `${leftPct}%`;
      tooltip.style.top = "22px";
      tooltip.classList.remove("hidden");
    };

    svg.addEventListener("pointermove", (ev) => showTip(ev.clientX));
    svg.addEventListener("pointerleave", () => {
      crosshair.setAttribute("opacity", "0");
      tooltip.classList.add("hidden");
    });

    el.chartContainer.append(svg, tooltip);
    for (const s of series) el.chartLegend.append(makeLegend(s.label, s.color));
  }

  function makeLegend(label, color) {
    const item = node("span", "legend-item");
    const sw = node("span", "legend-swatch");
    sw.style.background = color;
    item.append(sw, node("span", "", label));
    return item;
  }

  function getLiveQueueItems() {
    const nowSec = Math.floor(Date.now() / 1000);
    const hasStatsPages = Array.isArray(state.stats?.pages);
    const activeSlots = new Set(state.pages.map((p) => p.slot));
    return (state.feed?.queue || [])
      .filter((q) => !hasStatsPages || activeSlots.has(q.slot))
      .map((q) => ({
        ...q,
        is_future: q.scheduled_publish_time >= nowSec,
      }));
  }

  function renderUpNext() {
    el.upnextList.textContent = "";
    const upcoming = getLiveQueueItems().filter((q) => q.is_future).slice(0, 5);
    el.upnextSubtitle.textContent = upcoming.length
      ? `Earliest scheduled Reels in ${tzShortLabel()}`
      : "No upcoming Reels found in schedule log";

    if (upcoming.length === 0) {
      el.upnextList.append(node("p", "state-text", "No upcoming scheduled Reels in queue right now."));
      return;
    }

    for (const q of upcoming) {
      const btn = node("button", "list-row list-row-btn");
      btn.type = "button";
      btn.addEventListener("click", () => openDrawer(q.slot));

      const main = node("div", "list-row-main");
      main.append(node("p", "list-row-title", cleanText(q.title)));
      const sub = node("p", "list-row-sub");
      sub.append(node("span", `page-tag ${slotClass(q.slot)}`, q.page_name));
      if (q.label) sub.append(node("span", "", q.label));
      if (q.thumbnail_status === "uploaded") sub.append(node("span", "", "Cover OK"));
      main.append(sub);

      const right = node("div", "list-row-right");
      right.append(
        node("strong", "", fmtTimeOnly(q.scheduled_publish_time)),
        node("span", "", fmtRelative(q.scheduled_publish_time) || ""),
      );

      btn.append(main, right);
      el.upnextList.append(btn);
    }
  }

  function renderPortfolio() {
    el.portfolioList.textContent = "";
    for (const p of state.pages) {
      const btn = node("button", "list-row list-row-btn");
      btn.type = "button";
      btn.addEventListener("click", () => openDrawer(p.slot));

      const mono = pageLogo(p);

      const main = node("div", "list-row-main");
      main.append(node("p", "list-row-title", p.name));
      const schedTxt = (p.videos_scheduled || 0) === 0 ? "No queue" : `${fmtNum(p.videos_scheduled)} queued`;
      main.append(node("p", "list-row-sub", `${fmtNum(p.videos_uploaded)} live · ${schedTxt} · ${fmtNum(p.followers_count)} followers`));

      const badge = getBadge(p);
      btn.append(mono, main, node("span", `status-badge ${badge.cls}`, badge.text));
      el.portfolioList.append(btn);
    }
  }

  /* ----------------------------------------------------------------------
     Rendering: Pages View
     ---------------------------------------------------------------------- */
  function getBadge(page) {
    if (!page.enabled) return { text: "Paused", cls: "status-paused" };
    if (page.status === "error" || page.status === "missing_credentials") return { text: "Error", cls: "status-error" };
    if (page.status === "partial") return { text: "Partial", cls: "status-partial" };
    if ((page.videos_scheduled || 0) === 0 && page.status === "ok") return { text: "No Queue", cls: "status-warn" };
    if (page.status === "ok") return { text: "Active", cls: "status-ok" };
    return { text: "Pending", cls: "status-missing" };
  }

  function renderPages() {
    const q = state.pageQuery.trim().toLowerCase();
    let list = [...state.pages];

    if (state.pageFilter === "active") list = list.filter((p) => p.enabled && p.status === "ok");
    if (state.pageFilter === "no_queue") list = list.filter((p) => (p.videos_scheduled || 0) === 0);
    if (state.pageFilter === "attention") {
      list = list.filter((p) => p.status !== "ok" || !p.enabled || (p.videos_scheduled || 0) === 0);
    }
    if (q) {
      list = list.filter((p) =>
        [p.name, p.username, p.category, p.page_id, p.slot].some((v) => String(v || "").toLowerCase().includes(q)),
      );
    }

    const byNumDesc = (k) => (a, b) => (b[k] ?? -1) - (a[k] ?? -1);
    if (state.pageSort === "followers_desc") list.sort(byNumDesc("followers_count"));
    if (state.pageSort === "scheduled_desc") list.sort(byNumDesc("videos_scheduled"));
    if (state.pageSort === "uploaded_desc") list.sort(byNumDesc("videos_uploaded"));
    if (state.pageSort === "next_asc") {
      list.sort((a, b) => {
        const ta = a.next_post_at ? new Date(a.next_post_at).getTime() : Infinity;
        const tb = b.next_post_at ? new Date(b.next_post_at).getTime() : Infinity;
        return ta - tb;
      });
    }

    el.pagesCountNote.textContent = `Showing ${list.length} of ${state.pages.length} connected Pages · Times in ${tzShortLabel()}`;
    el.pagesGrid.textContent = "";

    if (list.length === 0) {
      const empty = node("div", "state-panel glass-surface");
      empty.style.gridColumn = "1 / -1";
      empty.append(
        node("h2", "state-title", "No matching Pages"),
        node("p", "state-text", "Try clearing your search or status filter."),
      );
      el.pagesGrid.append(empty);
      return;
    }

    for (const p of list) {
      const card = node("article", "page-card glass-surface");

      const head = node("div", "page-card-head");
      const idWrap = node("div", "page-identity");
      const mono = pageLogo(p);
      const tg = node("div", "page-title-group");
      tg.append(
        node("h2", "page-card-name", p.name),
        node("p", "page-card-sub", p.username ? `@${p.username}` : p.category || p.slot),
      );
      idWrap.append(mono, tg);
      const b = getBadge(p);
      head.append(idWrap, node("span", `status-badge ${b.cls}`, b.text));

      const metrics = node("div", "metrics-grid");
      metrics.append(
        makeMetric("Followers", fmtNum(p.followers_count)),
        makeMetric("Page Likes", fmtNum(p.likes_count)),
        makeMetric("Published", fmtNum(p.videos_uploaded)),
        makeMetric("Scheduled", fmtNum(p.videos_scheduled), (p.videos_scheduled || 0) === 0),
      );

      const slotsRow = node("div", "slots-row");
      if (p.schedule_times?.length) {
        for (const t of p.schedule_times) slotsRow.append(node("span", "slot-pill", formatIstSlot(t)));
      } else {
        slotsRow.append(node("span", "slot-pill", "No schedule slots"));
      }

      const nextRow = node("div", "next-post-row");
      nextRow.append(
        node("span", "next-post-label", "Next post"),
        node(
          "span",
          "next-post-value",
          p.next_post_at ? `${fmtDateTime(p.next_post_at)} · ${fmtRelative(p.next_post_at)}` : EM_DASH,
        ),
      );

      card.append(head, metrics, slotsRow, nextRow);

      if (p.error) card.append(node("p", "card-error-note", p.error));

      const footer = node("div", "card-footer");
      const detailsBtn = node("button", "btn btn-primary btn-sm", "Details");
      detailsBtn.type = "button";
      detailsBtn.style.flex = "1";
      detailsBtn.addEventListener("click", () => openDrawer(p.slot));
      footer.append(detailsBtn);

      const safeUrl = sanitizeUrl(p.page_url);
      if (safeUrl) {
        const openA = node("a", "btn btn-glass btn-sm", "Open ↗");
        openA.href = safeUrl;
        openA.target = "_blank";
        openA.rel = "noopener noreferrer";
        openA.style.flex = "1";
        footer.append(openA);
      }

      if (p.page_id) {
        const copyBtn = node("button", "icon-btn", "");
        copyBtn.type = "button";
        copyBtn.title = `Copy Page ID ${p.page_id}`;
        copyBtn.setAttribute("aria-label", `Copy Page ID for ${p.name}`);
        const svgNS = "http://www.w3.org/2000/svg";
        const svgIcon = document.createElementNS(svgNS, "svg");
        svgIcon.setAttribute("class", "icon");
        svgIcon.setAttribute("viewBox", "0 0 24 24");
        svgIcon.setAttribute("aria-hidden", "true");
        svgIcon.setAttribute("fill", "none");
        svgIcon.setAttribute("stroke", "currentColor");
        svgIcon.setAttribute("stroke-width", "2");
        svgIcon.setAttribute("stroke-linecap", "round");
        svgIcon.setAttribute("stroke-linejoin", "round");
        const rect = document.createElementNS(svgNS, "rect");
        rect.setAttribute("x", "9");
        rect.setAttribute("y", "9");
        rect.setAttribute("width", "13");
        rect.setAttribute("height", "13");
        rect.setAttribute("rx", "2");
        const path = document.createElementNS(svgNS, "path");
        path.setAttribute("d", "M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1");
        svgIcon.append(rect, path);
        copyBtn.append(svgIcon);
        copyBtn.addEventListener("click", () => copyToClipboard(p.page_id, `Copied ${p.name} Page ID`));
        footer.append(copyBtn);
      }

      card.append(footer);
      el.pagesGrid.append(card);
    }
  }

  function makeMetric(label, value, warn = false) {
    const m = node("div", "metric-item");
    m.append(node("span", "metric-label", label), node("span", `metric-value${warn ? " is-warn" : ""}`, value));
    return m;
  }

  /* ----------------------------------------------------------------------
     Rendering: Queue Timeline
     ---------------------------------------------------------------------- */
  function getFilteredQueue() {
    const q = state.queueQuery.trim().toLowerCase();
    let items = getLiveQueueItems();
    if (state.queueScope === "upcoming") {
      items = items.filter((x) => x.is_future).sort((a, b) => a.scheduled_publish_time - b.scheduled_publish_time);
    } else if (state.queueScope === "past") {
      items = items.filter((x) => !x.is_future).sort((a, b) => b.scheduled_publish_time - a.scheduled_publish_time);
    } else {
      items.sort((a, b) => b.scheduled_publish_time - a.scheduled_publish_time);
    }
    if (state.queuePage !== "all") items = items.filter((x) => x.slot === state.queuePage);
    if (q) {
      items = items.filter((x) =>
        [x.title, x.page_name, x.label, x.slot, x.fb_video_id].some((v) => String(v || "").toLowerCase().includes(q)),
      );
    }
    return items;
  }

  function renderQueue() {
    const filtered = getFilteredQueue();
    el.queueSubtitle.textContent = `${filtered.length} ${filtered.length === 1 ? "Reel" : "Reels"} · Grouped by calendar day in ${tzShortLabel()}`;
    el.queueContainer.textContent = "";

    const slice = filtered.slice(0, state.queueLimit);
    if (slice.length === 0) {
      const empty = node("div", "state-panel glass-surface");
      empty.append(
        node("h2", "state-title", "No Reels match this view"),
        node("p", "state-text", "Try switching between Upcoming / Recent or clearing filters."),
      );
      el.queueContainer.append(empty);
      el.queueMoreWrap.classList.add("hidden");
      return;
    }

    const groups = new Map();
    for (const item of slice) {
      const key = dayKey(item.scheduled_publish_time);
      if (!groups.has(key)) groups.set(key, { firstTs: item.scheduled_publish_time, items: [] });
      groups.get(key).items.push(item);
    }

    for (const group of groups.values()) {
      const panel = node("section", "day-group glass-surface");
      const head = node("div", "day-header");
      head.append(
        node("h2", "day-title", fmtDayHeading(group.firstTs)),
        node("span", "day-count", `${group.items.length} ${group.items.length === 1 ? "Reel" : "Reels"}`),
      );
      const list = node("div", "flat-list");
      for (const q of group.items) {
        const row = node("div", "list-row");
        const time = node("div", "queue-time-badge", fmtTimeOnly(q.scheduled_publish_time));
        const main = node("div", "list-row-main");
        main.append(node("p", "list-row-title", cleanText(q.title)));
        const sub = node("p", "list-row-sub");
        sub.append(node("span", `page-tag ${slotClass(q.slot)}`, q.page_name));
        if (q.label) sub.append(node("span", "", q.label));
        if (q.thumbnail_status === "uploaded") sub.append(node("span", "", "Cover OK"));
        main.append(sub);

        const right = node("div", "list-row-right");
        if (!q.is_future && q.fb_video_id) {
          const link = node("a", "status-badge status-ok", "Watch ↗");
          link.href = `https://www.facebook.com/reel/${encodeURIComponent(q.fb_video_id)}`;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.style.textDecoration = "none";
          right.append(link);
        } else {
          right.append(
            node("span", "status-badge status-neutral", q.is_future ? "Scheduled" : "Published"),
            node("span", "", fmtRelative(q.scheduled_publish_time) || ""),
          );
        }
        row.append(time, main, right);
        list.append(row);
      }
      panel.append(head, list);
      el.queueContainer.append(panel);
    }

    el.queueMoreWrap.classList.toggle("hidden", filtered.length <= state.queueLimit);
    el.queueMoreBtn.textContent = `Show more (${filtered.length - slice.length} remaining)`;
  }

  /* ----------------------------------------------------------------------
     Rendering: Activity View
     ---------------------------------------------------------------------- */
  function renderActivity() {
    const eng = state.feed?.engagement || {};
    el.actRepliesTotal.textContent = fmtNum(eng.replies_total);
    el.actFirstTotal.textContent = fmtNum(eng.first_comments_total);

    el.engagementBars.textContent = "";
    const byPage = eng.by_page || {};
    const maxEng = Math.max(
      1,
      ...state.pages.map((p) => (byPage[p.slot]?.replies || 0) + (byPage[p.slot]?.first_comments || 0)),
    );
    for (const p of state.pages) {
      const stats = byPage[p.slot] || { replies: 0, first_comments: 0 };
      const row = node("div", "stack-bar-row");
      row.style.marginBottom = "12px";
      const top = node("div", "stack-bar-top");
      top.append(
        node("strong", "", p.name),
        node("span", "stack-bar-meta", `${stats.first_comments} first · ${stats.replies} replies`),
      );
      const track = node("div", "stack-track");
      const segFirst = node("div", "stack-seg-pub");
      segFirst.style.width = `${(stats.first_comments / maxEng) * 100}%`;
      const segRep = node("div", "stack-seg-sched");
      segRep.style.width = `${(stats.replies / maxEng) * 100}%`;
      track.append(segFirst, segRep);
      row.append(top, track);
      el.engagementBars.append(row);
    }

    el.activityList.textContent = "";
    const hasStatsPages = Array.isArray(state.stats?.pages);
    const activeSlots = new Set(state.pages.map((p) => p.slot));
    let events = (Array.isArray(eng.recent_activity) ? eng.recent_activity : []).filter(
      (e) => !hasStatsPages || activeSlots.has(e.slot),
    );
    if (state.activityFilter !== "all") events = events.filter((e) => e.kind === state.activityFilter);

    if (events.length === 0) {
      el.activityList.append(node("p", "state-text", "No automated engagement events match this filter."));
      return;
    }

    for (const ev of events) {
      const row = node("div", "list-row");
      const main = node("div", "list-row-main");
      main.append(node("p", "list-row-title", cleanText(ev.preview || "Automated comment")));
      const sub = node("p", "list-row-sub");
      sub.append(
        node("span", `page-tag ${slotClass(ev.slot)}`, ev.page_name || ev.slot),
        node("span", "", ev.kind === "reply" ? "Auto Reply" : "First Comment"),
      );
      main.append(sub);
      const right = node("div", "list-row-right");
      right.append(
        node("strong", "", fmtTimeOnly(ev.at)),
        node("span", "", fmtRelative(ev.at) || ""),
      );
      row.append(main, right);
      el.activityList.append(row);
    }
  }

  function renderAll() {
    renderOverview();
    renderPages();
    renderQueue();
    renderActivity();
    if (state.drawerSlot) populateDrawer(state.drawerSlot);
  }

  /* ----------------------------------------------------------------------
     Page Detail Drawer (focus-managed)
     ---------------------------------------------------------------------- */
  function openDrawer(slot) {
    const p = state.pages.find((x) => x.slot === slot);
    if (!p) return;
    state.lastFocused = document.activeElement;
    state.drawerSlot = slot;
    populateDrawer(slot);
    el.drawer.classList.remove("hidden");
    setTimeout(() => el.drawerCloseBtn.focus(), 20);
  }

  function populateDrawer(slot) {
    const p = state.pages.find((x) => x.slot === slot);
    if (!p) return;
    pageLogo(p, el.drawerMonogram);
    el.drawerTitle.textContent = p.name;
    el.drawerSub.textContent = p.username ? `@${p.username} · ${p.category || p.slot}` : p.category || p.slot;

    el.drawerBody.textContent = "";

    // Actions row
    const actionRow = node("div", "hero-actions");
    const safeUrl = sanitizeUrl(p.page_url);
    if (safeUrl) {
      const a = node("a", "btn btn-primary btn-sm", "Open on Facebook ↗");
      a.href = safeUrl;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      actionRow.append(a);
    }
    if (p.page_id) {
      const c = node("button", "btn btn-glass btn-sm", `Copy ID (${p.page_id})`);
      c.type = "button";
      c.addEventListener("click", () => copyToClipboard(p.page_id, `Copied ${p.name} Page ID`));
      actionRow.append(c);
    }
    el.drawerBody.append(actionRow);

    // Metrics
    const metrics = node("div", "metrics-grid");
    metrics.append(
      makeMetric("Followers", fmtNum(p.followers_count)),
      makeMetric("Page Likes", fmtNum(p.likes_count)),
      makeMetric("Published", fmtNum(p.videos_uploaded)),
      makeMetric("Scheduled", fmtNum(p.videos_scheduled), (p.videos_scheduled || 0) === 0),
    );
    el.drawerBody.append(metrics);

    // Schedule info
    const schedSec = node("div", "");
    schedSec.append(node("h3", "drawer-section-title", `Daily Posting Slots (${tzShortLabel()})`));
    const slots = node("div", "slots-row");
    for (const t of p.schedule_times || []) slots.append(node("span", "slot-pill", formatIstSlot(t)));
    if (!p.schedule_times?.length) slots.append(node("span", "slot-pill", "None configured"));
    schedSec.append(slots);
    if (p.schedule_times_note) {
      const note = node("p", "panel-subtitle", p.schedule_times_note);
      note.style.marginTop = "8px";
      schedSec.append(note);
    }
    el.drawerBody.append(schedSec);

    // Engagement
    const eng = state.feed?.engagement?.by_page?.[p.slot];
    if (eng) {
      const engSec = node("div", "");
      engSec.append(node("h3", "drawer-section-title", "Auto Engagement"));
      engSec.append(
        node(
          "p",
          "page-subtitle",
          `${eng.first_comments} first comments posted · ${eng.replies} comment replies sent.`,
        ),
      );
      el.drawerBody.append(engSec);
    }

    // Upcoming queue for this page
    const upcoming = getLiveQueueItems().filter((q) => q.slot === p.slot && q.is_future).slice(0, 8);
    const qSec = node("div", "");
    qSec.append(node("h3", "drawer-section-title", `Next Scheduled Reels (${upcoming.length})`));
    if (upcoming.length === 0) {
      qSec.append(node("p", "page-subtitle", "No upcoming Reels queued for this Page."));
    } else {
      const list = node("div", "flat-list");
      for (const q of upcoming) {
        const row = node("div", "list-row");
        const main = node("div", "list-row-main");
        main.append(
          node("p", "list-row-title", cleanText(q.title)),
          node("p", "list-row-sub", `${fmtDateTime(q.scheduled_publish_time)} ${tzShortLabel()}${q.label ? ` · ${q.label}` : ""}`),
        );
        row.append(main);
        list.append(row);
      }
      qSec.append(list);
    }
    el.drawerBody.append(qSec);
  }

  function closeDrawer() {
    el.drawer.classList.add("hidden");
    state.drawerSlot = null;
    if (state.lastFocused && typeof state.lastFocused.focus === "function") state.lastFocused.focus();
  }

  /* ----------------------------------------------------------------------
     Export & Clipboard
     ---------------------------------------------------------------------- */
  async function copyToClipboard(text, successMsg) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(successMsg, "ok");
    } catch {
      showToast("Clipboard permission denied", "error");
    }
  }

  function exportQueueCsv() {
    const rows = getFilteredQueue();
    if (!rows.length) {
      showToast("No Reels to export for current filter", "error");
      return;
    }
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const header = ["page_slot", "page_name", "status", "scheduled_time_local", "title", "label", "thumbnail_status", "fb_video_id"];
    const lines = [header.join(",")];
    for (const r of rows) {
      lines.push(
        [
          esc(r.slot),
          esc(r.page_name),
          esc(r.is_future ? "scheduled" : "published"),
          esc(r.scheduled_time_local || fmtDateTime(r.scheduled_publish_time)),
          esc(cleanText(r.title)),
          esc(r.label || ""),
          esc(r.thumbnail_status || ""),
          esc(r.fb_video_id || ""),
        ].join(","),
      );
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `facebook-automation-queue-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1500);
    showToast(`Exported ${rows.length} Reels to CSV`, "ok");
  }

  /* ----------------------------------------------------------------------
     View routing & Auth modal
     ---------------------------------------------------------------------- */
  function setView(viewName, updateHash = true) {
    const target = VIEWS.includes(viewName) ? viewName : "overview";
    state.view = target;
    for (const v of VIEWS) {
      document.getElementById(`view-${v}`).classList.toggle("hidden", v !== target);
    }
    document.querySelectorAll("[data-view]").forEach((btn) => {
      const active = btn.dataset.view === target;
      btn.classList.toggle("is-active", active);
      if (btn.getAttribute("role") === "tab") btn.setAttribute("aria-selected", String(active));
      if (active) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    if (updateHash && window.location.hash !== `#${target}`) {
      window.history.replaceState(null, "", `#${target}`);
    }
    window.scrollTo({ top: 0, behavior: "instant" });
  }

  function openModal() {
    state.lastFocused = document.activeElement;
    el.modalError.classList.add("hidden");
    el.modalError.textContent = "";
    el.tokenInput.value = "";
    el.tokenInput.type = "password";
    const signedIn = Boolean(state.token && state.user);
    el.modalSignedInBox.classList.toggle("hidden", !signedIn);
    if (signedIn) {
      el.userLogin.textContent = `@${state.user.login}`;
      const av = sanitizeUrl(state.user.avatar_url);
      if (av) {
        el.userAvatar.src = av;
        el.userAvatar.classList.remove("hidden");
      }
    }
    el.modal.classList.remove("hidden");
    setTimeout(() => (signedIn ? el.modalCloseBtn : el.tokenInput).focus(), 20);
  }

  function closeModal() {
    el.modal.classList.add("hidden");
    el.tokenInput.value = "";
    if (state.lastFocused && typeof state.lastFocused.focus === "function") state.lastFocused.focus();
  }

  function disconnectToken(reload = true) {
    state.token = null;
    state.user = null;
    clearStoredToken();
    el.authBtnLabel.textContent = "Connect";
    if (reload) {
      showToast("Disconnected GitHub token", "ok");
      loadAll(false);
    }
  }

  function trapFocus(container, ev) {
    if (ev.key !== "Tab") return;
    const focusables = [...container.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])')].filter(
      (n) => !n.classList.contains("hidden") && n.offsetParent !== null,
    );
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    if (ev.shiftKey && document.activeElement === first) {
      ev.preventDefault();
      last.focus();
    } else if (!ev.shiftKey && document.activeElement === last) {
      ev.preventDefault();
      first.focus();
    }
  }

  function startRelativeTimer() {
    if (state.relativeTimer) clearInterval(state.relativeTimer);
    state.relativeTimer = setInterval(() => {
      updateSourcePill();
      renderOverview();
      if (state.view === "pages") renderPages();
      if (state.view === "queue") renderQueue();
    }, 60000);
  }

  /* ----------------------------------------------------------------------
     Event Wiring
     ---------------------------------------------------------------------- */
  document.querySelectorAll("[data-view]").forEach((btn) => {
    btn.addEventListener("click", () => setView(btn.dataset.view));
  });
  window.addEventListener("hashchange", () => setView(window.location.hash.replace("#", ""), false));

  el.gotoQueueBtn.addEventListener("click", () => setView("queue"));
  el.gotoPagesBtn.addEventListener("click", () => setView("pages"));

  el.tzSelect.value = ["Asia/Kolkata", "America/New_York", "local"].includes(state.tz) ? state.tz : "Asia/Kolkata";
  el.tzSelect.addEventListener("change", () => {
    state.tz = el.tzSelect.value;
    writeLocal(TZ_KEY, state.tz);
    renderAll();
    showToast(`Timezone switched to ${tzShortLabel()}`, "ok");
  });

  el.refreshBtn.addEventListener("click", () => loadAll(true));
  el.bannerRetryBtn.addEventListener("click", () => loadAll(true));
  el.bannerDismissBtn.addEventListener("click", hideBanner);

  el.exportCsvBtn.addEventListener("click", exportQueueCsv);
  el.queueExportBtn.addEventListener("click", exportQueueCsv);
  el.copyJsonBtn.addEventListener("click", () => {
    if (!state.stats) return showToast("No snapshot loaded yet", "error");
    copyToClipboard(JSON.stringify(state.stats, null, 2), "Copied stats JSON snapshot");
  });

  document.querySelectorAll("[data-chart]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.chartMode = btn.dataset.chart;
      document.querySelectorAll("[data-chart]").forEach((b) => b.classList.toggle("is-active", b === btn));
      renderChart();
    });
  });

  el.pagesSearch.addEventListener("input", () => {
    state.pageQuery = el.pagesSearch.value;
    renderPages();
  });
  el.pagesSort.addEventListener("change", () => {
    state.pageSort = el.pagesSort.value;
    renderPages();
  });
  document.querySelectorAll("[data-page-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.pageFilter = btn.dataset.pageFilter;
      document.querySelectorAll("[data-page-filter]").forEach((b) => b.classList.toggle("is-active", b === btn));
      renderPages();
    });
  });

  el.queueSearch.addEventListener("input", () => {
    state.queueQuery = el.queueSearch.value;
    state.queueLimit = QUEUE_PAGE_SIZE;
    renderQueue();
  });
  el.queuePageFilter.addEventListener("change", () => {
    state.queuePage = el.queuePageFilter.value;
    state.queueLimit = QUEUE_PAGE_SIZE;
    renderQueue();
  });
  document.querySelectorAll("[data-queue-scope]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.queueScope = btn.dataset.queueScope;
      state.queueLimit = QUEUE_PAGE_SIZE;
      document.querySelectorAll("[data-queue-scope]").forEach((b) => b.classList.toggle("is-active", b === btn));
      renderQueue();
    });
  });
  el.queueMoreBtn.addEventListener("click", () => {
    state.queueLimit += QUEUE_PAGE_SIZE;
    renderQueue();
  });

  document.querySelectorAll("[data-activity-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.activityFilter = btn.dataset.activityFilter;
      document.querySelectorAll("[data-activity-filter]").forEach((b) => b.classList.toggle("is-active", b === btn));
      renderActivity();
    });
  });

  el.drawerCloseBtn.addEventListener("click", closeDrawer);
  el.drawer.addEventListener("click", (ev) => {
    if (ev.target === el.drawer) closeDrawer();
  });
  el.drawer.addEventListener("keydown", (ev) => trapFocus(el.drawer, ev));

  el.authBtn.addEventListener("click", openModal);
  el.modalCloseBtn.addEventListener("click", closeModal);
  el.modalCancelBtn.addEventListener("click", closeModal);
  el.modal.addEventListener("click", (ev) => {
    if (ev.target === el.modal) closeModal();
  });
  el.modal.addEventListener("keydown", (ev) => trapFocus(el.modal, ev));

  el.toggleTokenBtn.addEventListener("click", () => {
    const show = el.tokenInput.type === "password";
    el.tokenInput.type = show ? "text" : "password";
    el.toggleTokenBtn.setAttribute("aria-label", show ? "Hide token" : "Show token");
  });

  el.modalSignOutBtn.addEventListener("click", () => {
    closeModal();
    disconnectToken(true);
  });

  el.signinForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const tok = el.tokenInput.value.trim();
    if (!tok) {
      el.modalError.textContent = "Please enter a GitHub Personal Access Token.";
      el.modalError.classList.remove("hidden");
      return;
    }
    el.modalSubmitBtn.disabled = true;
    el.modalSubmitBtn.textContent = "Connecting…";
    try {
      const user = await githubFetch("/user", tok);
      state.token = tok;
      state.user = user;
      saveStoredToken(tok, el.rememberCheckbox.checked);
      closeModal();
      showToast(`Connected as @${user.login}`, "ok");
      await loadAll(true);
    } catch (err) {
      el.modalError.textContent = err?.message || "Could not verify token.";
      el.modalError.classList.remove("hidden");
    } finally {
      el.modalSubmitBtn.disabled = false;
      el.modalSubmitBtn.textContent = "Connect";
    }
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      if (!el.modal.classList.contains("hidden")) closeModal();
      else if (!el.drawer.classList.contains("hidden")) closeDrawer();
      return;
    }
    const tag = (ev.target?.tagName || "").toLowerCase();
    if (["input", "textarea", "select"].includes(tag) || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if (ev.key === "1") setView("overview");
    if (ev.key === "2") setView("pages");
    if (ev.key === "3") setView("queue");
    if (ev.key === "4") setView("activity");
    if (ev.key.toLowerCase() === "r") loadAll(true);
    if (ev.key === "/") {
      const input = state.view === "queue" ? el.queueSearch : el.pagesSearch;
      if (state.view === "pages" || state.view === "queue") {
        ev.preventDefault();
        input.focus();
      }
    }
  });

  // Global resilience handlers
  window.addEventListener("unhandledrejection", () => {
    showToast("Unexpected background error — try Refresh", "error");
  });

  /* ----------------------------------------------------------------------
     Boot
     ---------------------------------------------------------------------- */
  (async function init() {
    const initialView = window.location.hash.replace("#", "");
    setView(VIEWS.includes(initialView) ? initialView : "overview", false);

    // Show cached snapshot immediately if available for instant paint
    const cached = readCache();
    if (cached?.stats) {
      applyData({ stats: cached.stats, history: cached.history, feed: cached.feed, mode: "cached" });
    }

    if (state.token) {
      try {
        state.user = await githubFetch("/user", state.token);
      } catch {
        disconnectToken(false);
      }
    }
    await loadAll(false);
  })();
})();
