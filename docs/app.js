import { avatar } from "./photos.js";
import { site, model } from "./platform.js";
import { chart, spark, distribution, clearChart } from "./charts.js";
import {
  el,
  svg,
  icon,
  button,
  link,
  select,
  empty,
  badge,
  fmt,
  date,
  list,
  byTime,
  save,
  zoneName,
  display,
  when,
} from "./ui.js";

const $ = (s) => document.querySelector(s);
const yt = site.platform === "youtube";
const repo = "https://github.com/RamX571/" + site.platform + "-automation";
const singular = yt ? "Channel" : "Page";
const filters = { q: "", account: "", status: "", type: "", sort: "upcoming" };
const state = { raw: null, data: null, loaded: null, errors: [], busy: false, limit: 20 };
const refreshInterval = 2 * 60 * 1000;
let lastUpdate = 0;
const tone = (s) =>
  ["Connected", "Live", "Uploaded", "Active", "Success"].includes(s)
    ? "green"
    : ["Scheduled", "Queued", "Partial", "Pending"].includes(s)
      ? "amber"
      : ["Error", "Missing credentials", "Failure"].includes(s)
        ? "rose"
        : "neutral";
const info = (k, v) => el("div", "info", el("dt", "", k), el("dd", "", v ?? "—"));
const heading = (title, action) => el("div", "row section-head", el("h2", "", title), action);
const more = (to, label) => link("#" + to, "more", label, icon("arrow"));
const section = (title, ...items) => el("section", "panel pad", el("h2", "", title), ...items);
const compactTime = (t) => (t ? display(t) + " " + zoneName() : "—");
function current() {
  const view = location.hash.slice(1);
  const aliases = { queue: "videos", pages: "accounts", channels: "accounts", activity: "health" };
  if (Object.hasOwn(aliases, view)) return aliases[view];
  return Object.hasOwn(pages, view) ? view : "overview";
}
const pages = {
  overview: site.title,
  schedule: "Upcoming schedule",
  videos: "Video library",
  accounts: site.noun,
  health: "Automation health",
};

function theme() {
  const light = document.documentElement.dataset.theme === "light";
  $("#theme").replaceChildren(icon(light ? "moon" : "sun"));
  $("#theme").title = "Switch to " + (light ? "dark" : "light") + " mode";
  $("#theme").setAttribute("aria-label", $("#theme").title);
  $('meta[name="theme-color"]').content = getComputedStyle(document.documentElement)
    .getPropertyValue("--bg")
    .trim();
}
function setup() {
  document.querySelectorAll("[data-icon]").forEach((n) => n.replaceWith(icon(n.dataset.icon)));
  const menu = $("#switcher");
  menu.querySelectorAll("a")[yt ? 1 : 0].append(icon("check"));
  document.addEventListener("click", (e) => {
    if (!menu.contains(e.target)) menu.open = false;
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && menu.open) {
      menu.open = false;
      menu.querySelector("summary").focus();
    }
    if (
      e.key === "/" &&
      !e.metaKey &&
      !e.ctrlKey &&
      !e.altKey &&
      !$("#detail").open &&
      !e.target.matches("input,select")
    ) {
      e.preventDefault();
      if (current() !== "videos") location.hash = "videos";
      requestAnimationFrame(() => $("#search")?.focus());
    }
  });
  menu.addEventListener("focusout", (e) => {
    if (e.relatedTarget && !menu.contains(e.relatedTarget)) menu.open = false;
  });
  $("#theme").onclick = () => {
    const t = document.documentElement.dataset.theme === "light" ? "dark" : "light";
    document.documentElement.dataset.theme = t;
    save("theme", t);
    theme();
  };
  theme();
  $("#zone").onclick = () => {
    save("zone", zoneName() === "IST" ? "local" : "ist");
    render();
  };
  $("#refresh").onclick = load;
  $("#detail").onclick = (e) => {
    if (e.target === $("#detail")) $("#detail").close();
  };
  $(".skip").onclick = (e) => {
    e.preventDefault();
    $("#main").focus();
  };
  window.addEventListener("hashchange", () => {
    if ($("#detail").open) $("#detail").close();
    render();
    $("#main").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  });
  window.addEventListener("online", load);
  window.addEventListener("offline", notice);
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) {
      tick();
      if (Date.now() - state.loaded > 30000) refreshVisible();
    }
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) refreshVisible();
  });
  setInterval(refreshVisible, refreshInterval);
  setInterval(tick, 1000);
  render();
  load();
}
// Check for newly connected accounts while the dashboard stays open.
function canRefresh() {
  return (
    !document.hidden &&
    navigator.onLine &&
    !$("#detail").open &&
    !document.activeElement.matches("#content input, #content select")
  );
}
function refreshVisible() {
  if (canRefresh()) load({ background: true });
}
async function fetchFile(key, name, background) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch("./data/" + name + ".json", {
      cache: background ? "no-cache" : "no-store",
      signal: controller.signal,
    });
    if (!response.ok) throw new Error("Unavailable feed");
    const json = await response.json();
    if (!json || !site.valid[key](json)) throw new Error("Invalid feed");
    return json;
  } finally {
    clearTimeout(timer);
  }
}
async function load({ background = false } = {}) {
  if (state.busy) return;
  state.busy = true;
  $("#refresh").disabled = true;
  $("#content").setAttribute("aria-busy", "true");
  const files = Object.entries(site.files);
  const results = await Promise.allSettled(files.map(([key, name]) => fetchFile(key, name, background)));
  state.busy = false;
  $("#refresh").disabled = false;
  $("#content").setAttribute("aria-busy", "false");
  if (background && !canRefresh()) return;
  const next = {};
  const errors = [];
  results.forEach((result, i) => {
    const [key, name] = files[i];
    if (result.status === "fulfilled") next[key] = result.value;
    else errors.push(name + ".json");
  });
  // Keep the last usable view on a failed background request. Do not reset
  // focus, scroll or chart interactions when a successful poll is unchanged.
  if (background && state.data && errors.length) {
    state.errors = errors;
    notice();
    return;
  }
  if (
    background &&
    !state.errors.length &&
    Date.now() - lastUpdate < 900000 &&
    JSON.stringify(next) === JSON.stringify(state.raw)
  ) {
    state.loaded = Date.now();
    return;
  }
  state.errors = errors;
  if (Object.keys(next).length) {
    state.raw = next;
    state.loaded = Date.now();
    state.data = model(next);
  }
  lastUpdate = Date.now();
  render();
}
function notice() {
  const banner = $("#notice");
  const offline = !navigator.onLine;
  const problem = offline || state.errors.length > 0;
  banner.hidden = !problem;
  if (problem) {
    const message = offline ? "You’re offline." : "Could not load " + state.errors.join(", ") + ".";
    banner.replaceChildren(
      el("span", "", message, state.data ? " Showing available data." : ""),
      button("control", load, icon("refresh"), "Retry"),
    );
  }
  const label = !state.data ? "Unavailable" : offline ? "Offline" : problem ? "Partial data" : "Synced";
  $("#source").replaceChildren(badge(problem ? "amber" : "green", label));
}
function tick() {
  const data = state.data;
  if (!data) return;
  const next = [data.upcoming[0], data.runs?.[0]].filter(Boolean).sort(byTime)[0];
  if (next && next.time <= Date.now()) {
    state.data = model(state.raw);
    render();
    return;
  }
  document.querySelectorAll("[data-countdown]").forEach((n) => {
    const remaining = Math.ceil((Number(n.dataset.countdown) - Date.now()) / 1000);
    const pad = (v) => String(Math.floor(v)).padStart(2, "0");
    n.textContent =
      (remaining >= 86400 ? Math.floor(remaining / 86400) + "d " : "") +
      pad((remaining % 86400) / 3600) +
      ":" +
      pad((remaining % 3600) / 60) +
      ":" +
      pad(remaining % 60);
  });
}
function render() {
  clearChart();
  const view = current();
  const content = $("#content");
  const data = state.data;
  $("h1").textContent = pages[view];
  $("#zone span").textContent = zoneName();
  $("#zone").setAttribute(
    "aria-label",
    zoneName() + " time. Switch to " + (zoneName() === "IST" ? "local time" : "IST"),
  );
  document.querySelectorAll("nav a").forEach((a) => {
    if (a.hash === "#" + view) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  if (!data && (state.busy || !state.errors.length)) return;
  notice();
  if (!data) {
    content.replaceChildren(empty("Dashboard unavailable", "Check your connection and retry."));
    return;
  }
  $("#updated").textContent = (yt ? "Latest record" : "Last updated") + " · " + compactTime(data.updated);
  $("#updated").title = "Feed fetched " + compactTime(state.loaded);
  if (view === "overview") {
    content.replaceChildren(metrics(data), el("div", "split", chart(data), nextPanel(data)), recent(data));
  } else if (view === "schedule") content.replaceChildren(schedule(data));
  else if (view === "accounts") content.replaceChildren(accounts(data));
  else if (view === "health") content.replaceChildren(health(data));
  else content.replaceChildren(library(data));
  tick();
}

function accountPhoto(key, name) {
  return avatar(state.data.accounts.find((account) => account.key === key) || { name });
}
function metrics(d) {
  const visible = d.accounts.length > 5 ? d.accounts.slice(-3) : d.accounts;
  const stack = link("#accounts", "stack", ...visible.map(avatar));
  stack.setAttribute("aria-label", "View all " + site.noun.toLowerCase());
  if (!visible.length) stack.hidden = true;
  const remaining = d.accounts.length - visible.length;
  if (remaining) stack.append(el("span", "extra", "+" + fmt(remaining)));
  const old = d.points.at(-2);
  const delta = (key, text) => {
    if (yt || old?.[key] == null || d[key] == null) return text;
    const diff = d[key] - old[key];
    return diff
      ? el(
          "span",
          "change",
          el("b", diff > 0 ? "positive" : "", (diff > 0 ? "+" : "") + fmt(diff)),
          " since last sync",
        )
      : text;
  };
  const card = (symbol, label, value, caption, graph, color) =>
    el(
      "article",
      "panel metric",
      el("div", "metric-label", el("span", "tile " + color, icon(symbol)), label),
      el("div", "row number", el("strong", "mono", fmt(value)), graph),
      el("div", "caption", caption),
    );
  return el(
    "div",
    "metrics",
    card(
      yt ? "video" : "flag",
      "Connected " + site.noun.toLowerCase(),
      d.connected,
      yt
        ? d.accounts.length === 1
          ? d.accounts[0].name
          : "In channel config"
        : fmt(d.configured) + " configured",
      stack,
      "brand",
    ),
    card(
      "play",
      site.completed,
      d.uploaded,
      delta("uploaded", yt ? fmt(d.uhd) + " in 4K" : "Meta snapshot"),
      yt ? null : spark(d.points, "uploaded", "var(--plot)"),
      "green",
    ),
    card(
      "clock",
      "Scheduled",
      d.scheduled,
      delta("scheduled", yt ? "Future releases" : "Meta snapshot"),
      spark(d.points, "scheduled", "var(--gold)"),
      "amber",
    ),
    card(
      "users",
      site.audience,
      d.audience,
      delta("audience", yt ? "Channel snapshot" : fmt(d.likes) + " page likes"),
      spark(d.points, "audience", "var(--violet)"),
      "purple",
    ),
  );
}
function waves() {
  const group = svg("svg", {
    viewBox: "0 0 400 120",
    preserveAspectRatio: "none",
    class: "waves",
    "aria-hidden": true,
    fill: "none",
    stroke: "currentColor",
    "stroke-width": 0.85,
  });
  for (let i = 0; i < 27; i++) {
    group.append(
      svg("path", {
        d:
          "M0 " +
          (36 + i * 4) +
          " C100 " +
          (42 + i * 4) +
          " 130 " +
          (148 - i * 3) +
          " 225 " +
          (64 + i * 1.5) +
          " S340 " +
          (6 + i * 5) +
          " 410 " +
          (39 - i * 2.3),
      }),
    );
  }
  return group;
}
function countdown(next) {
  const timer = el("strong", "timer mono");
  timer.dataset.countdown = next.time;
  return el(
    "div",
    "count",
    waves(),
    el("div", "counter-label", icon("clock"), next.workflow ? "Next workflow in" : "Next publish in"),
    timer,
    el("span", "counter-meta", when(next.time) + " " + zoneName()),
  );
}
function eventRow(v) {
  const body = el(
    "div",
    "event-meta",
    el("strong", "", v.workflow ? v.title : v.name),
    el("span", "sub", v.workflow ? v.name : v.title),
  );
  const time = el(
    "div",
    "event-time",
    el("strong", "mono", display(v.time, "time")),
    el("span", "sub", when(v.time).split(" · ")[0]),
  );
  const children = [
    v.workflow ? el("span", "tile brand", icon("pulse")) : accountPhoto(v.key, v.name),
    body,
    time,
  ];
  if (v.workflow) return link(repo + "/actions/workflows/daily-upload.yml", "event", ...children);
  if (!v.status) return el("div", "event", ...children);
  return button("event", () => detail(v), ...children);
}
function nextPanel(d) {
  const items = d.upcoming.length ? d.upcoming : d.runs || [];
  const card = el("section", "panel next", heading("Up next", more("schedule", "Schedule")));
  if (!items.length) {
    card.append(empty("No upcoming releases", "Future publish times will appear here."));
    return card;
  }
  card.append(countdown(items[0]), ...items.slice(0, 2).map(eventRow));
  if (items[0].workflow)
    card.append(
      el(
        "p",
        "sub workflow-note",
        state.raw.uploaded ? "No videos have a future publish date." : "Upload history unavailable.",
      ),
    );
  return card;
}
function schedule(d) {
  const all = [...d.upcoming, ...(d.runs || [])].sort(byTime);
  const panel = el(
    "section",
    "panel timeline",
    heading("Timeline · " + zoneName(), more("videos", "All videos")),
  );
  if (!all.length) {
    panel.append(empty("Schedule is clear", "There are no upcoming times in the feed."));
    return panel;
  }
  const next = d.upcoming[0] || d.runs[0];
  panel.append(countdown(next));
  if (yt)
    panel.append(
      el(
        "p",
        "sub",
        "Workflow times are planned checks for uploads. Only videos with a future publish date count as scheduled.",
      ),
    );
  let day = "";
  for (const v of all) {
    const label = display(v.time, "full");
    if (label !== day) {
      panel.append(el("h3", "date", label));
      day = label;
    }
    panel.append(eventRow(v));
  }
  return panel;
}
function videoLink(v) {
  if (!v.url) return el("span", "no-link", "—");
  const a = link(v.url, "open", icon("out"));
  a.setAttribute("aria-label", "Open video · " + v.title);
  a.title = "Open on " + (yt ? "YouTube" : "Facebook");
  return a;
}
function table(videos, full) {
  if (!videos.length)
    return empty(
      "No videos found",
      full ? "Try another search or clear your filters." : "No completed videos are in the feed.",
    );
  const table = el("table", "videos");
  const body = el("tbody");
  const labels = ["Video", singular, "Type", "Status", "Date · " + zoneName(), "Link"];
  table.append(el("thead", "", el("tr", "", ...labels.map((l) => el("th", "", l)))), body);
  for (const v of videos) {
    const td = (cls, ...children) => el("td", cls, ...children);
    const title = button(
      "title",
      () => detail(v),
      el("span", "tile brand", icon("play")),
      el("span", "", v.title),
    );
    title.title = v.title;
    const account = el("div", "account-line", accountPhoto(v.key, v.name), v.name);
    const type = el("span", "kind", icon("film"), v.type);
    body.append(
      el(
        "tr",
        "",
        td("video-title", title),
        td("owner", account),
        td("type", type),
        td("status", badge(tone(v.status), v.status)),
        td("date-cell", display(v.time)),
        td("external", videoLink(v)),
      ),
    );
  }
  return table;
}
function recent(d) {
  const videos = d.videos
    .filter((v) => v.status === (yt ? "Uploaded" : "Live"))
    .sort((a, b) => b.time - a.time)
    .slice(0, 5);
  const note = yt
    ? "The log confirms uploads. Visibility may have changed since upload."
    : "Live is inferred from elapsed publish slots. Meta totals cover all videos, including those outside this log.";
  return el(
    "section",
    "panel feed",
    heading("Recent videos", more("videos", "View all")),
    table(videos, false),
    videos.length ? el("p", "sub footnote", note) : null,
  );
}
function detail(v) {
  const dialog = $("#detail");
  const title = el("h2", "", v.title);
  title.id = "detail-title";
  const close = button("plain", () => dialog.close(), icon("close"));
  close.setAttribute("aria-label", "Close details");
  const facts = el(
    "dl",
    "",
    info(singular, el("span", "account-line", accountPhoto(v.key, v.name), v.name)),
    info("Video ID", el("code", "", v.id || "—")),
    info("Format", v.type),
  );
  if (yt)
    facts.append(
      info("Uploaded", compactTime(v.recorded)),
      info("Publish slot", compactTime(v.published)),
      info("Privacy at upload", v.privacy),
      info("Resolution", v.resolution || "—"),
      info("Source", v.source),
    );
  else
    facts.append(info("Publish slot", compactTime(v.time)), info("Cover", v.cover), info("Label", v.label));
  const panel = el(
    "div",
    "dialog-panel",
    el("div", "row", badge(tone(v.status), v.status), close),
    title,
    facts,
  );
  if (v.status === "Live")
    panel.append(
      el("p", "sub explain", "Live is inferred from the publish slot. Open Facebook to confirm visibility."),
    );
  if (v.url)
    panel.append(link(v.url, "control primary", "Open on " + (yt ? "YouTube" : "Facebook"), icon("out")));
  dialog.replaceChildren(panel);
  dialog.showModal();
}
function download(videos) {
  const csv = (rows) =>
    rows
      .map((row) =>
        row
          .map((v) => {
            const s = String(v ?? "");
            return '"' + (/^[\s]*[=+@-]/.test(s) ? "'" : "") + s.replaceAll('"', '""') + '"';
          })
          .join(","),
      )
      .join("\r\n");
  const rows = [
    ["Video", singular, "Status", "Type", "Date (UTC)", "Video ID", "URL"],
    ...videos.map((v) => [
      v.title,
      v.name,
      v.status,
      v.type,
      v.time ? new Date(v.time).toISOString() : "",
      v.id,
      v.url,
    ]),
  ];
  const url = URL.createObjectURL(new Blob(["\ufeff", csv(rows)], { type: "text/csv;charset=utf-8" }));
  const a = link(url, "");
  a.download = site.platform + "-videos.csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}
function library(d) {
  const input = el("input");
  input.type = "search";
  input.id = "search";
  input.placeholder = "Search videos or IDs";
  input.value = filters.q;
  input.setAttribute("aria-label", "Search videos or IDs");
  const output = el("div", "results");
  const total = el("span", "sub");
  total.setAttribute("role", "status");
  const reset = button(
    "plain",
    () => {
      Object.assign(filters, { q: "", account: "", status: "", type: "", sort: "upcoming" });
      state.limit = 20;
      render();
      $("#search").focus();
    },
    "Reset",
  );
  const csv = button("control", null, icon("download"), "CSV");
  function update() {
    const { q, account, status, type, sort } = filters;
    const term = q.toLowerCase().trim();
    const rows = d.videos.filter(
      (v) =>
        (!account || v.key === account) &&
        (!status || v.status === status) &&
        (!type || v.type === type) &&
        [v.name, v.title, v.id, v.label, v.filename, v.privacy, v.resolution, v.source]
          .join(" ")
          .toLowerCase()
          .includes(term),
    );
    const order = {
      recent: (a, b) => b.time - a.time,
      oldest: byTime,
      name: (a, b) => String(a.title).localeCompare(String(b.title)),
      upcoming: (a, b) =>
        Number(b.status === "Scheduled") - Number(a.status === "Scheduled") ||
        (a.status === "Scheduled" ? byTime(a, b) : byTime(b, a)),
    };
    rows.sort(order[sort]);
    total.textContent = fmt(rows.length) + " of " + fmt(d.videos.length) + " videos";
    csv.disabled = !rows.length;
    csv.onclick = () => download(rows);
    output.replaceChildren(table(rows.slice(0, state.limit), true));
    if (rows.length > state.limit) {
      output.append(
        button(
          "control load-more",
          () => {
            const old = state.limit;
            state.limit += 20;
            update();
            output.querySelectorAll(".title")[old]?.focus();
          },
          "Show more",
        ),
      );
    }
  }
  const pick = (key, label, choices) =>
    select(label, choices, filters[key], (v) => {
      filters[key] = v;
      state.limit = 20;
      update();
    });
  const options = (all, options) => [["", all], ...options.map((v) => [v, v])];
  const accounts = new Map(d.accounts.map((a) => [a.key, a.name]));
  for (const v of d.videos) if (v.key && !accounts.has(v.key)) accounts.set(v.key, v.name);
  const toolbar = el(
    "div",
    "filters",
    el("div", "search", icon("search"), input),
    pick("account", singular, [["", "All " + site.noun.toLowerCase()], ...accounts]),
    pick(
      "status",
      "Status",
      options("All statuses", [yt ? "Uploaded" : "Live", "Scheduled", "Queued", "Error"]),
    ),
    pick("type", "Video type", options("All types", [yt ? "Short" : "Reel", "Long"])),
    pick("sort", "Sort videos", [
      ["recent", "Newest first"],
      ["oldest", "Oldest first"],
      ["upcoming", "Next up"],
      ["name", "Title A–Z"],
    ]),
  );
  input.oninput = () => {
    filters.q = input.value;
    state.limit = 20;
    update();
  };
  update();
  const note = yt
    ? "Dates show the publish slot when set. Uploaded means recorded in the log. Public visibility is unverified."
    : "Live is inferred from elapsed publish slots. This log includes upcoming and recent videos. Meta totals may differ.";
  return el(
    "section",
    "panel feed library",
    toolbar,
    el("div", "row library-actions", total, el("div", "line", reset, csv)),
    output,
    el("p", "sub footnote", note),
  );
}
function accounts(d) {
  const grid = el("div", "account-grid");
  for (const a of d.accounts) {
    const name = el(
      "div",
      "identity",
      avatar(a),
      el("div", "", el("h2", "", a.name), el("span", "sub", a.handle || singular)),
      badge(tone(a.state), a.state),
    );
    const facts = el(
      "dl",
      "",
      info(singular + " ID", el("code", "", a.id || "—")),
      info(site.audience, fmt(a.audience)),
      info(site.completed, fmt(a.uploaded)),
      info("Scheduled", fmt(a.scheduled)),
    );
    if (yt) facts.append(info("Channel videos", fmt(a.total)), info("Drive queue", "Unavailable"));
    else facts.append(info("Page likes", fmt(a.likes)));
    const slots = Array.isArray(a.slots) ? a.slots : [];
    facts.append(info(yt ? "Workflow · IST" : "Daily slots · IST", slots.join(" / ") || "—"));
    if (!yt && slots.length) {
      const [m, day, y] = display(Date.now(), "key", "Asia/Kolkata").split("/");
      const times = slots.map((time) => {
        const stamp = date(y + "-" + m + "-" + day + "T" + time + ":00+05:30");
        const prior = display(stamp, "key", "America/New_York") !== display(stamp, "key", "Asia/Kolkata");
        return display(stamp, "time", "America/New_York") + (prior ? " (−1d)" : "");
      });
      facts.append(info("US Eastern", times.join(" / ")));
    }
    const next = d.upcoming.find((v) => v.key === a.key);
    facts.append(info("Next publish", compactTime(next?.time)));
    const showVideos = button(
      "control",
      () => {
        Object.assign(filters, { account: a.key, q: "", status: "", type: "", sort: "upcoming" });
        state.limit = 20;
        location.hash = "videos";
      },
      icon("video"),
      "Videos",
    );
    grid.append(
      el(
        "section",
        "panel pad",
        name,
        facts,
        a.error ? el("p", "error", String(a.error)) : null,
        el(
          "div",
          "row",
          showVideos,
          a.url ? link(a.url, "more", "Open " + singular.toLowerCase(), icon("out")) : null,
        ),
      ),
    );
  }
  if (!d.accounts.length) return empty("No " + site.noun.toLowerCase(), "No account data is available.");
  return el("div", "flow", grid, section("Video distribution", distribution(d)));
}
async function workflowStatus(path, target) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 8000);
  try {
    const response = await fetch(
      "https://api.github.com/repos/RamX571/" +
        site.platform +
        "-automation/actions/workflows/" +
        path +
        "/runs?per_page=1",
      { signal: controller.signal, credentials: "omit" },
    );
    if (!response.ok) throw new Error("Workflow status unavailable");
    const run = (await response.json()).workflow_runs?.[0];
    if (!run) {
      target.replaceChildren(badge("neutral", "No runs"));
      return;
    }
    const status = String(run.conclusion || run.status || "unknown")
      .replaceAll("_", " ")
      .replace(/^./, (c) => c.toUpperCase());
    target.replaceChildren(badge(tone(status), status));
    target.title = "Latest run · " + compactTime(date(run.created_at));
  } catch {
    target.replaceChildren(badge("neutral", "Unavailable"));
  } finally {
    clearTimeout(timer);
  }
}
function health(d) {
  const workflow = section("GitHub Actions");
  for (const [label, file, key] of site.workflows) {
    const status = el("span", "", badge("neutral", "Checking"));
    workflow.append(
      link(
        repo + "/actions/workflows/" + file,
        "job",
        el("div", "", el("strong", "", label), el("span", "sub", d.cadence?.[key] || file)),
        status,
        icon("out"),
      ),
    );
    workflowStatus(file, status);
  }
  workflow.append(
    el(
      "div",
      "row",
      link(repo, "more", "Repository", icon("out")),
      link(repo + "/actions", "more", "All runs", icon("out")),
    ),
  );
  const issues = d.accounts.filter((a) => ["Missing credentials", "Error", "Partial"].includes(a.state));
  const token = yt
    ? "Not reported"
    : issues.length
      ? "Check pages"
      : d.accounts.length && d.accounts.every((a) => a.state === "Connected")
        ? "API accessible"
        : "Unknown";
  const infoBox = section(
    "Data & access",
    el(
      "dl",
      "",
      info("Last sync", compactTime(state.loaded)),
      info(yt ? "Latest record" : "Meta snapshot", compactTime(d.updated)),
      info(
        yt ? "YouTube token" : "Meta access at sync",
        badge(issues.length ? "amber" : token === "API accessible" ? "green" : "neutral", token),
      ),
      info(
        "Data files",
        badge(state.errors.length ? "amber" : "green", state.errors.length ? "Incomplete" : "Available"),
      ),
    ),
    el("p", "sub", "The feed does not expose token expiry. Use controls for authenticated diagnostics."),
    link("controls.html", "more", "Open controls", icon("arrow")),
  );
  const grid = el("div", "health-grid", infoBox, workflow);
  if (yt) {
    const s = d.settings;
    grid.append(
      section(
        "Upload defaults",
        el(
          "dl",
          "",
          info("Source mode", s?.source_mode),
          info("Privacy", s?.default_privacy_status),
          info("4K upscale", s?.upscale_4k == null ? "—" : s.upscale_4k ? "Enabled" : "Disabled"),
          info("Drive queue", "Unavailable"),
        ),
      ),
      section(
        "Channel statistics",
        ...d.accounts.map((a) =>
          el(
            "dl",
            "",
            info(a.name, fmt(a.audience) + " subscribers"),
            info("Last channel sync", compactTime(a.synced)),
            info("Likes", fmt(a.likes)),
          ),
        ),
      ),
    );
  } else {
    const eng = d.engagement;
    const activeKeys = new Set(d.accounts.map((a) => a.key));
    const events = list(eng?.recent_activity).filter((ev) => !state.raw?.stats || activeKeys.has(ev.slot));
    const activity = section("Recent comments");
    for (const ev of events) {
      activity.append(
        el(
          "div",
          "comment",
          accountPhoto(ev.slot, ev.page_name),
          el(
            "div",
            "",
            el("strong", "", ev.page_name || ev.slot),
            el(
              "span",
              "sub",
              " · " + (ev.kind === "reply" ? "Reply" : "First comment") + " · " + compactTime(date(ev.at)),
            ),
            el("p", "", ev.preview),
          ),
        ),
      );
    }
    if (!events.length)
      activity.append(empty("No comments", "No engagement events in the feed."));
    grid.append(
      section(
        "Publishing log",
        el(
          "dl",
          "",
          info("Generated", compactTime(d.feedTime)),
          info("All records", fmt(d.queue?.total_logged)),
          info("Covers uploaded", fmt(d.queue?.thumbnail_uploaded_count)),
          info("First comments", fmt(eng?.first_comments_total)),
          info("Replies", fmt(eng?.replies_total)),
        ),
      ),
      section(
        "Page access",
        el("dl", "", ...d.accounts.map((a) => info(a.name, badge(tone(a.state), a.state)))),
      ),
      activity,
    );
  }
  return grid;
}
setup();
