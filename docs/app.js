"use strict";

(() => {
  const REPO_OWNER = "RamX571";
  const REPO_NAME = "facebook-automation";
  const GITHUB_API = "https://api.github.com";
  const STATS_PATH = "state/page_stats.json";
  const PAGES_CONFIG_PATH = "config/pages.json";
  const STORAGE_KEY = "fb_auto_gh_pat_v1";
  const EM_DASH = "\u2014";

  const el = {
    authBtn: document.getElementById("auth-btn"),
    ctaSignInBtn: document.getElementById("cta-signin-btn"),
    refreshBtn: document.getElementById("refresh-btn"),
    emptyRefreshBtn: document.getElementById("empty-refresh-btn"),
    userChip: document.getElementById("user-chip"),
    userAvatar: document.getElementById("user-avatar"),
    userLogin: document.getElementById("user-login"),
    lastUpdated: document.getElementById("last-updated"),

    totalPages: document.getElementById("total-pages"),
    totalPagesSub: document.getElementById("total-pages-sub"),
    totalFollowers: document.getElementById("total-followers"),
    totalFollowersSub: document.getElementById("total-followers-sub"),
    totalLikes: document.getElementById("total-likes"),
    totalLikesSub: document.getElementById("total-likes-sub"),
    totalScheduled: document.getElementById("total-scheduled"),
    totalNextPost: document.getElementById("total-next-post"),

    banner: document.getElementById("status-banner"),
    bannerTitle: document.getElementById("banner-title"),
    bannerMessage: document.getElementById("banner-message"),
    bannerLink: document.getElementById("banner-link"),
    bannerRetryBtn: document.getElementById("banner-retry-btn"),

    signedOutState: document.getElementById("signed-out-state"),
    loadingState: document.getElementById("loading-state"),
    emptyState: document.getElementById("empty-state"),
    emptyText: document.getElementById("empty-text"),
    pagesSection: document.getElementById("pages-section"),
    pagesCountNote: document.getElementById("pages-count-note"),
    pagesGrid: document.getElementById("pages-grid"),

    modal: document.getElementById("signin-modal"),
    modalCloseBtn: document.getElementById("modal-close-btn"),
    modalCancelBtn: document.getElementById("modal-cancel-btn"),
    modalSubmitBtn: document.getElementById("modal-submit-btn"),
    modalError: document.getElementById("modal-error"),
    signinForm: document.getElementById("signin-form"),
    tokenInput: document.getElementById("token-input"),
    toggleTokenBtn: document.getElementById("toggle-token-btn"),
    rememberCheckbox: document.getElementById("remember-checkbox"),
  };

  let activeToken = null;
  let activeStats = null;
  let relativeTimer = null;
  let lastFocusedElement = null;

  /* ----------------------------------------------------------------------
     Storage helpers (token never leaves browser except to api.github.com)
     ---------------------------------------------------------------------- */
  function readStoredToken() {
    try {
      return sessionStorage.getItem(STORAGE_KEY) || localStorage.getItem(STORAGE_KEY) || null;
    } catch {
      return null;
    }
  }

  function saveStoredToken(token, remember) {
    clearStoredToken();
    try {
      if (remember) {
        localStorage.setItem(STORAGE_KEY, token);
      } else {
        sessionStorage.setItem(STORAGE_KEY, token);
      }
    } catch {
      // Storage unavailable (private mode); keep token in memory only.
    }
  }

  function clearStoredToken() {
    try {
      sessionStorage.removeItem(STORAGE_KEY);
      localStorage.removeItem(STORAGE_KEY);
    } catch {
      // Ignore storage access errors.
    }
  }

  /* ----------------------------------------------------------------------
     Formatting & safety helpers (no fake numbers, safe DOM only)
     ---------------------------------------------------------------------- */
  function isFiniteNumber(val) {
    return typeof val === "number" && Number.isFinite(val);
  }

  function formatNumber(val) {
    if (!isFiniteNumber(val)) return EM_DASH;
    return new Intl.NumberFormat("en-US").format(val);
  }

  function sanitizeHttpUrl(raw) {
    if (!raw || typeof raw !== "string") return null;
    try {
      const parsed = new URL(raw);
      return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.toString() : null;
    } catch {
      return null;
    }
  }

  function formatDateTime(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    return new Intl.DateTimeFormat("en-US", {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    }).format(d);
  }

  function formatRelativeTime(iso) {
    if (!iso) return null;
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return null;
    const diffMs = d.getTime() - Date.now();
    const absMin = Math.round(Math.abs(diffMs) / 60000);
    if (absMin < 1) return diffMs >= 0 ? "now" : "just now";
    if (absMin < 60) return diffMs >= 0 ? `in ${absMin}m` : `${absMin}m ago`;
    const hours = Math.floor(absMin / 60);
    const mins = absMin % 60;
    if (hours < 24) {
      return diffMs >= 0
        ? `in ${hours}h${mins ? ` ${mins}m` : ""}`
        : `${hours}h ago`;
    }
    const days = Math.floor(hours / 24);
    const remHours = hours % 24;
    return diffMs >= 0
      ? `in ${days}d${remHours ? ` ${remHours}h` : ""}`
      : `${days}d ago`;
  }

  function getInitials(name) {
    const clean = (name || "?").trim();
    const parts = clean.split(/\s+/).filter(Boolean);
    if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
    return clean.slice(0, 2).toUpperCase();
  }

  function decodeBase64Utf8(b64) {
    const clean = (b64 || "").replace(/\s+/g, "");
    const binary = atob(clean);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i += 1) {
      bytes[i] = binary.charCodeAt(i);
    }
    return new TextDecoder("utf-8").decode(bytes);
  }

  function fallbackPageUrl(pageCfg) {
    if (!pageCfg) return null;
    if (pageCfg.public_profile_id) {
      const slug = (pageCfg.name || "Page").replace(/[^A-Za-z0-9]+/g, "-").replace(/^-|-$/g, "") || "Page";
      return `https://www.facebook.com/people/${encodeURIComponent(slug)}/${encodeURIComponent(pageCfg.public_profile_id)}/`;
    }
    if (pageCfg.page_id) {
      return `https://www.facebook.com/${encodeURIComponent(pageCfg.page_id)}`;
    }
    return null;
  }

  /* ----------------------------------------------------------------------
     GitHub API Client
     ---------------------------------------------------------------------- */
  async function githubFetch(path, token) {
    const resp = await fetch(`${GITHUB_API}${path}`, {
      method: "GET",
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${token}`,
        "X-GitHub-Api-Version": "2022-11-28",
      },
      cache: "no-store",
    });

    if (resp.status === 401) {
      const err = new Error("Your GitHub token is invalid or expired.");
      err.code = 401;
      throw err;
    }
    if (resp.status === 403) {
      const remaining = resp.headers.get("X-RateLimit-Remaining");
      const msg =
        remaining === "0"
          ? "GitHub API rate limit reached. Please wait a few minutes and retry."
          : "Access denied. Ensure your token has Contents: Read-only access to RamX571/facebook-automation.";
      const err = new Error(msg);
      err.code = 403;
      throw err;
    }
    if (resp.status === 404) {
      const err = new Error("Requested file was not found in the repository.");
      err.code = 404;
      throw err;
    }
    if (!resp.ok) {
      const err = new Error(`GitHub API returned HTTP ${resp.status}.`);
      err.code = resp.status;
      throw err;
    }
    return resp.json();
  }

  async function fetchRepoJson(repoPath, token) {
    const data = await githubFetch(`/repos/${REPO_OWNER}/${REPO_NAME}/contents/${repoPath}`, token);
    if (!data || typeof data.content !== "string") {
      throw new Error(`Unexpected response while reading ${repoPath}.`);
    }
    try {
      return JSON.parse(decodeBase64Utf8(data.content));
    } catch {
      throw new Error(`Could not parse JSON in ${repoPath}.`);
    }
  }

  /* ----------------------------------------------------------------------
     Merge config/pages.json with state/page_stats.json (zero fake defaults)
     ---------------------------------------------------------------------- */
  function mergePages(configJson, statsJson) {
    const cfgPages = Array.isArray(configJson?.pages) ? configJson.pages : [];
    const statPages = Array.isArray(statsJson?.pages) ? statsJson.pages : [];
    const statBySlot = new Map(statPages.map((p) => [p.slot, p]));

    if (cfgPages.length === 0) {
      return statPages;
    }

    const merged = cfgPages.map((cfg) => {
      const st = statBySlot.get(cfg.slot);
      if (st) {
        return {
          ...st,
          enabled: typeof st.enabled === "boolean" ? st.enabled : Boolean(cfg.enabled),
          page_url: st.page_url || fallbackPageUrl(cfg),
        };
      }
      return {
        slot: cfg.slot,
        name: cfg.name || cfg.slot,
        page_id: cfg.page_id || null,
        enabled: Boolean(cfg.enabled),
        status: "missing",
        username: null,
        category: null,
        page_url: fallbackPageUrl(cfg),
        followers_count: null,
        likes_count: null,
        videos_uploaded: null,
        videos_scheduled: null,
        next_post_at: null,
        error: null,
      };
    });

    // Include any extra slot present in statsJson that isn't in configJson
    const seen = new Set(cfgPages.map((c) => c.slot));
    for (const st of statPages) {
      if (!seen.has(st.slot)) merged.push(st);
    }
    return merged;
  }

  function computeTotals(statsJson, pages) {
    const totalsFromFile = statsJson?.totals || {};
    const sumField = (key) => {
      const vals = pages.map((p) => p[key]).filter(isFiniteNumber);
      return vals.length > 0 ? vals.reduce((acc, v) => acc + v, 0) : null;
    };

    const configured = isFiniteNumber(totalsFromFile.configured_pages)
      ? totalsFromFile.configured_pages
      : pages.length || null;
    const connected = isFiniteNumber(totalsFromFile.connected_pages)
      ? totalsFromFile.connected_pages
      : pages.filter((p) => p.status === "ok" || p.status === "partial").length;

    const nowMs = Date.now();
    const upcoming = pages
      .filter((p) => p.next_post_at && !Number.isNaN(new Date(p.next_post_at).getTime()))
      .map((p) => ({ ms: new Date(p.next_post_at).getTime(), iso: p.next_post_at, name: p.name }))
      .filter((item) => item.ms >= nowMs - 60000)
      .sort((a, b) => a.ms - b.ms);

    return {
      configuredPages: configured,
      connectedPages: statsJson ? connected : null,
      followers: isFiniteNumber(totalsFromFile.followers_count) ? totalsFromFile.followers_count : sumField("followers_count"),
      likes: isFiniteNumber(totalsFromFile.likes_count) ? totalsFromFile.likes_count : sumField("likes_count"),
      scheduled: isFiniteNumber(totalsFromFile.videos_scheduled) ? totalsFromFile.videos_scheduled : sumField("videos_scheduled"),
      nextPostAt: upcoming.length > 0 ? upcoming[0].iso : (totalsFromFile.next_post_at || null),
      nextPostName: upcoming.length > 0 ? upcoming[0].name : (totalsFromFile.next_post_page?.name || null),
    };
  }

  /* ----------------------------------------------------------------------
     Rendering helpers
     ---------------------------------------------------------------------- */
  function hideBanner() {
    el.banner.classList.add("hidden");
    el.banner.classList.remove("is-error", "is-warn");
    el.bannerLink.classList.add("hidden");
    el.bannerRetryBtn.classList.add("hidden");
  }

  function showBanner({ kind, title, message, showActionsLink = false, showRetry = false }) {
    el.banner.classList.remove("hidden", "is-error", "is-warn");
    el.banner.classList.add(kind === "error" ? "is-error" : "is-warn");
    el.bannerTitle.textContent = title;
    el.bannerMessage.textContent = message;
    el.bannerLink.classList.toggle("hidden", !showActionsLink);
    el.bannerRetryBtn.classList.toggle("hidden", !showRetry);
  }

  function resetTotals() {
    el.totalPages.textContent = EM_DASH;
    el.totalPagesSub.textContent = "From config/pages.json";
    el.totalFollowers.textContent = EM_DASH;
    el.totalFollowersSub.textContent = "Total across Pages";
    el.totalLikes.textContent = EM_DASH;
    el.totalLikesSub.textContent = "Total fan count";
    el.totalScheduled.textContent = EM_DASH;
    el.totalNextPost.textContent = `Next post: ${EM_DASH}`;
  }

  function renderTotals(statsJson, pages) {
    const totals = computeTotals(statsJson, pages);

    if (isFiniteNumber(totals.connectedPages) && isFiniteNumber(totals.configuredPages)) {
      el.totalPages.textContent = formatNumber(totals.connectedPages);
      el.totalPagesSub.textContent = `${formatNumber(totals.connectedPages)} of ${formatNumber(totals.configuredPages)} configured`;
    } else if (isFiniteNumber(totals.configuredPages)) {
      el.totalPages.textContent = EM_DASH;
      el.totalPagesSub.textContent = `${formatNumber(totals.configuredPages)} configured in repo`;
    } else {
      el.totalPages.textContent = EM_DASH;
      el.totalPagesSub.textContent = "No Page data yet";
    }

    el.totalFollowers.textContent = formatNumber(totals.followers);
    el.totalLikes.textContent = formatNumber(totals.likes);
    el.totalScheduled.textContent = formatNumber(totals.scheduled);

    const nextFormatted = formatDateTime(totals.nextPostAt);
    const nextRel = formatRelativeTime(totals.nextPostAt);
    if (nextFormatted) {
      el.totalNextPost.textContent = `Next: ${nextFormatted}`;
      const who = totals.nextPostName ? `${totals.nextPostName} · ` : "";
      el.totalNextPost.title = `${who}${nextFormatted}${nextRel ? ` (${nextRel})` : ""}`;
    } else {
      el.totalNextPost.textContent = `Next post: ${EM_DASH}`;
      el.totalNextPost.removeAttribute("title");
    }
  }

  function buildMetricItem(label, valueText) {
    const wrap = document.createElement("div");
    wrap.className = "metric-item";
    const lbl = document.createElement("span");
    lbl.className = "metric-label";
    lbl.textContent = label;
    const val = document.createElement("span");
    val.className = "metric-value";
    val.textContent = valueText;
    wrap.append(lbl, val);
    return wrap;
  }

  function getBadgeInfo(page) {
    if (!page.enabled) return { text: "Paused", cls: "status-paused" };
    if (page.status === "ok") return { text: "Active", cls: "status-ok" };
    if (page.status === "partial") return { text: "Partial", cls: "status-partial" };
    if (page.status === "error" || page.status === "missing_credentials") return { text: "Error", cls: "status-error" };
    return { text: "Pending", cls: "status-missing" };
  }

  function buildPageCard(page) {
    const card = document.createElement("article");
    card.className = "page-card glass-surface";

    // Header
    const head = document.createElement("div");
    head.className = "page-card-head";

    const idWrap = document.createElement("div");
    idWrap.className = "page-identity";

    const monogram = document.createElement("div");
    monogram.className = "page-monogram";
    monogram.setAttribute("aria-hidden", "true");
    monogram.textContent = getInitials(page.name);

    const titleGroup = document.createElement("div");
    titleGroup.className = "page-title-group";

    const nameEl = document.createElement("h3");
    nameEl.className = "page-card-name";
    nameEl.textContent = (page.name || page.slot || "Page").trim();

    const subEl = document.createElement("p");
    subEl.className = "page-card-sub";
    const handle = page.username ? `@${page.username}` : page.category || page.slot || "";
    subEl.textContent = handle || EM_DASH;

    titleGroup.append(nameEl, subEl);
    idWrap.append(monogram, titleGroup);

    const badgeInfo = getBadgeInfo(page);
    const badge = document.createElement("span");
    badge.className = `status-badge ${badgeInfo.cls}`;
    badge.textContent = badgeInfo.text;

    head.append(idWrap, badge);

    // 2x2 Metrics
    const metrics = document.createElement("div");
    metrics.className = "metrics-grid";
    metrics.append(
      buildMetricItem("Followers", formatNumber(page.followers_count)),
      buildMetricItem("Page Likes", formatNumber(page.likes_count)),
      buildMetricItem("Videos Uploaded", formatNumber(page.videos_uploaded)),
      buildMetricItem("Videos Scheduled", formatNumber(page.videos_scheduled)),
    );

    // Next post
    const nextRow = document.createElement("div");
    nextRow.className = "next-post-row";
    const nextLbl = document.createElement("span");
    nextLbl.className = "next-post-label";
    nextLbl.textContent = "Next post";
    const nextVal = document.createElement("span");
    nextVal.className = "next-post-value";
    const npDate = formatDateTime(page.next_post_at);
    const npRel = formatRelativeTime(page.next_post_at);
    nextVal.textContent = npDate ? `${npDate}${npRel ? ` · ${npRel}` : ""}` : EM_DASH;
    nextRow.append(nextLbl, nextVal);

    card.append(head, metrics, nextRow);

    if (page.error) {
      const errNote = document.createElement("p");
      errNote.className = "card-error-note";
      errNote.textContent = page.error;
      card.append(errNote);
    }

    // Footer action
    const footer = document.createElement("div");
    footer.className = "card-footer";
    const safeUrl = sanitizeHttpUrl(page.page_url);
    if (safeUrl) {
      const openLink = document.createElement("a");
      openLink.className = "btn btn-glass btn-block";
      openLink.href = safeUrl;
      openLink.target = "_blank";
      openLink.rel = "noopener noreferrer";
      openLink.textContent = "Open Page";
      footer.append(openLink);
    } else {
      const disabledBtn = document.createElement("span");
      disabledBtn.className = "btn btn-glass btn-block";
      disabledBtn.setAttribute("aria-disabled", "true");
      disabledBtn.textContent = "No Page link";
      footer.append(disabledBtn);
    }
    card.append(footer);

    return card;
  }

  function renderPages(pages, statsJson) {
    el.pagesGrid.textContent = "";
    for (const page of pages) {
      el.pagesGrid.append(buildPageCard(page));
    }
    el.pagesCountNote.textContent = `${pages.length} ${pages.length === 1 ? "page" : "pages"}`;

    if (statsJson?.generated_at) {
      const abs = formatDateTime(statsJson.generated_at);
      const rel = formatRelativeTime(statsJson.generated_at);
      el.lastUpdated.textContent = abs
        ? `Updated ${abs}${rel ? ` (${rel})` : ""} · Auto-syncs every 6 hours`
        : "Auto-syncs every 6 hours via GitHub Actions";
    } else {
      el.lastUpdated.textContent = "Waiting for first Collect Page Stats run.";
    }
  }

  function showView(view) {
    el.signedOutState.classList.toggle("hidden", view !== "signed_out");
    el.loadingState.classList.toggle("hidden", view !== "loading");
    el.emptyState.classList.toggle("hidden", view !== "empty");
    el.pagesSection.classList.toggle("hidden", view !== "pages");
  }

  function updateAuthChrome(user) {
    const signedIn = Boolean(user);
    el.authBtn.textContent = signedIn ? "Sign out" : "Sign in";
    el.authBtn.classList.toggle("btn-primary", !signedIn);
    el.authBtn.classList.toggle("btn-glass", signedIn);
    el.refreshBtn.classList.toggle("hidden", !signedIn);
    el.userChip.classList.toggle("hidden", !signedIn);

    if (signedIn) {
      el.userLogin.textContent = `@${user.login}`;
      const avatar = sanitizeHttpUrl(user.avatar_url);
      if (avatar) {
        el.userAvatar.src = avatar;
        el.userAvatar.alt = `${user.login} avatar`;
        el.userAvatar.classList.remove("hidden");
      } else {
        el.userAvatar.classList.add("hidden");
      }
    } else {
      el.userLogin.textContent = "";
      el.userAvatar.removeAttribute("src");
      el.userAvatar.classList.add("hidden");
    }
  }

  /* ----------------------------------------------------------------------
     Data loading & lifecycle
     ---------------------------------------------------------------------- */
  function startRelativeTimer() {
    if (relativeTimer) clearInterval(relativeTimer);
    relativeTimer = setInterval(() => {
      if (activeStats) {
        renderTotals(activeStats.statsJson, activeStats.pages);
        renderPages(activeStats.pages, activeStats.statsJson);
      }
    }, 60000);
  }

  async function loadDashboardData(token) {
    hideBanner();
    showView("loading");

    try {
      const [configResult, statsResult] = await Promise.allSettled([
        fetchRepoJson(PAGES_CONFIG_PATH, token),
        fetchRepoJson(STATS_PATH, token),
      ]);

      // Propagate auth/rate-limit errors immediately
      for (const res of [configResult, statsResult]) {
        if (res.status === "rejected" && (res.reason?.code === 401 || res.reason?.code === 403)) {
          throw res.reason;
        }
      }

      const configJson = configResult.status === "fulfilled" ? configResult.value : null;
      const statsMissing = statsResult.status === "rejected" && statsResult.reason?.code === 404;
      const statsJson = statsResult.status === "fulfilled" ? statsResult.value : null;

      if (statsResult.status === "rejected" && !statsMissing) {
        throw statsResult.reason;
      }

      const pages = mergePages(configJson, statsJson);
      activeStats = { statsJson, pages };

      renderTotals(statsJson, pages);

      if (pages.length === 0) {
        el.lastUpdated.textContent = "No Pages found yet.";
        showView("empty");
        return;
      }

      renderPages(pages, statsJson);
      showView("pages");

      if (statsMissing) {
        showBanner({
          kind: "warn",
          title: "Waiting for first stats snapshot",
          message:
            "state/page_stats.json has not been generated yet. Run the Collect Page Stats workflow in GitHub Actions to replace “—” with live Meta metrics.",
          showActionsLink: true,
          showRetry: true,
        });
      } else {
        const failedCount = pages.filter((p) => p.status === "error" || p.status === "partial").length;
        if (failedCount > 0) {
          showBanner({
            kind: "warn",
            title: `${failedCount} ${failedCount === 1 ? "Page has" : "Pages have"} incomplete data`,
            message: "Missing fields are shown as “—”. Check the note on affected Page cards or inspect the Collect Page Stats workflow logs.",
            showActionsLink: true,
            showRetry: true,
          });
        }
      }
      startRelativeTimer();
    } catch (err) {
      activeStats = null;
      resetTotals();
      el.lastUpdated.textContent = "Unable to refresh statistics.";
      showBanner({
        kind: "error",
        title: "Could not load dashboard data",
        message: err?.message || "Unexpected error while reaching the GitHub API.",
        showRetry: err?.code !== 401,
      });
      if (err?.code === 401) {
        signOut(true);
        showBanner({
          kind: "error",
          title: "Session expired",
          message: "Your GitHub token was rejected (HTTP 401). Please sign in again with a valid token.",
          showRetry: false,
        });
      } else {
        showView("empty");
      }
    }
  }

  async function verifyAndSignIn(token, remember) {
    const trimmed = (token || "").trim();
    if (!trimmed) {
      throw new Error("Please enter a GitHub Personal Access Token.");
    }
    const user = await githubFetch("/user", trimmed);
    activeToken = trimmed;
    saveStoredToken(trimmed, remember);
    updateAuthChrome(user);
    await loadDashboardData(trimmed);
  }

  function signOut(preserveBanner = false) {
    activeToken = null;
    activeStats = null;
    if (relativeTimer) {
      clearInterval(relativeTimer);
      relativeTimer = null;
    }
    clearStoredToken();
    updateAuthChrome(null);
    resetTotals();
    el.pagesGrid.textContent = "";
    el.lastUpdated.textContent = "Sign in to load live Page statistics from GitHub.";
    if (!preserveBanner) hideBanner();
    showView("signed_out");
  }

  /* ----------------------------------------------------------------------
     Modal control
     ---------------------------------------------------------------------- */
  function openModal() {
    lastFocusedElement = document.activeElement;
    el.modalError.classList.add("hidden");
    el.modalError.textContent = "";
    el.tokenInput.value = "";
    el.tokenInput.type = "password";
    el.toggleTokenBtn.setAttribute("aria-label", "Show token");
    el.modal.classList.remove("hidden");
    setTimeout(() => el.tokenInput.focus(), 20);
  }

  function closeModal() {
    el.modal.classList.add("hidden");
    el.tokenInput.value = "";
    if (lastFocusedElement && typeof lastFocusedElement.focus === "function") {
      lastFocusedElement.focus();
    }
  }

  /* ----------------------------------------------------------------------
     Event listeners
     ---------------------------------------------------------------------- */
  el.authBtn.addEventListener("click", () => {
    if (activeToken) {
      signOut(false);
    } else {
      openModal();
    }
  });

  el.ctaSignInBtn.addEventListener("click", openModal);
  el.modalCloseBtn.addEventListener("click", closeModal);
  el.modalCancelBtn.addEventListener("click", closeModal);

  el.modal.addEventListener("click", (ev) => {
    if (ev.target === el.modal) closeModal();
  });

  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && !el.modal.classList.contains("hidden")) {
      closeModal();
    }
  });

  el.toggleTokenBtn.addEventListener("click", () => {
    const showing = el.tokenInput.type === "text";
    el.tokenInput.type = showing ? "password" : "text";
    el.toggleTokenBtn.setAttribute("aria-label", showing ? "Show token" : "Hide token");
  });

  el.signinForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    el.modalError.classList.add("hidden");
    el.modalError.textContent = "";

    const token = el.tokenInput.value.trim();
    const remember = el.rememberCheckbox.checked;
    if (!token) {
      el.modalError.textContent = "Please paste your GitHub Personal Access Token.";
      el.modalError.classList.remove("hidden");
      return;
    }

    el.modalSubmitBtn.disabled = true;
    el.modalSubmitBtn.textContent = "Signing in…";
    try {
      await verifyAndSignIn(token, remember);
      closeModal();
    } catch (err) {
      el.modalError.textContent = err?.message || "Could not verify token with GitHub.";
      el.modalError.classList.remove("hidden");
    } finally {
      el.modalSubmitBtn.disabled = false;
      el.modalSubmitBtn.textContent = "Sign in";
    }
  });

  const handleRefresh = () => {
    if (activeToken) {
      loadDashboardData(activeToken);
    } else {
      openModal();
    }
  };

  el.refreshBtn.addEventListener("click", handleRefresh);
  el.emptyRefreshBtn.addEventListener("click", handleRefresh);
  el.bannerRetryBtn.addEventListener("click", handleRefresh);

  /* ----------------------------------------------------------------------
     Initial boot
     ---------------------------------------------------------------------- */
  (async function init() {
    resetTotals();
    const saved = readStoredToken();
    if (!saved) {
      showView("signed_out");
      return;
    }
    showView("loading");
    try {
      const user = await githubFetch("/user", saved);
      activeToken = saved;
      updateAuthChrome(user);
      await loadDashboardData(saved);
    } catch (err) {
      signOut(true);
      showBanner({
        kind: "error",
        title: "Saved session expired",
        message: err?.message || "Please sign in again with your GitHub token.",
      });
    }
  })();
})();
