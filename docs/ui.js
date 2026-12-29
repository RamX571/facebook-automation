const paths = {
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  video: "M5 4h14q3 0 3 3v10q0 3-3 3H5q-3 0-3-3V7q0-3 3-3ZM10 9l5 3-5 3Z",
  calendar:
    "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2ZM7 3v4M17 3v4M3 10h18M8 14h.01M12 14h.01M16 14h.01M8 17h.01M12 17h.01",
  users:
    "M15 21v-2a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v2M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Zm4-3.8a4 4 0 0 1 0 7.6M21 21v-2a4 4 0 0 0-3-3.9",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  switch: "M7 9l5-5 5 5M7 15l5 5 5-5",
  sliders:
    "M4 7h5m5 0h6M4 17h8m5 0h3M14 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm3 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
  globe: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM2 12h20M12 2q-9 10 0 20 9-10 0-20Z",
  refresh: "M21 4v6h-6M3 20v-6h6M3.4 9a9 9 0 0 1 15.2-3L21 9M3 15l2.4 3a9 9 0 0 0 15.2-3",
  sun: "M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5m11-11L19 5",
  moon: "M21 13a9 9 0 1 1-10-10 8 8 0 0 0 10 10Z",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  out: "M6 18 18 6M7 6h11v11",
  down: "M6 9l6 6 6-6",
  play: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM10 8l6 4-6 4Z",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 6v6l4 2",
  flag: "M5 22V4q4-3 8-1t7 0v11q-3 2-7 0t-8 1",
  search: "M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 0 1 15 0ZM16 16l5 5",
  check: "M4 12l5 5L20 6",
  close: "M6 6l12 12M6 18 18 6",
  bars: "M4 20V10M12 20V4M20 20v-7",
  film: "M3 8h18v11q0 2-2 2H5q-2 0-2-2ZM3 8l-1-4 18-3 1 4ZM7 4l3 3m3-4 3 3M10 12l4 2.5-4 2.5Z",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  bell: "M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9ZM10 21h4",
  youtube: "M3 5Q0 6 0 12t3 7q9 1 18 0 3-1 3-7t-3-7Q12 4 3 5ZM10 9v6l5-3Z",
  facebook: "M14 23a11 11 0 1 0-4 0v-8H7v-4h3V8q0-5 7-4v4q-3-.5-3 1v2h3l-.5 4H14Z",
};
// Only DOM nodes and text nodes are inserted, including feed-sourced strings.
export function el(tag, cls, ...children) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  node.append(...children.filter((c) => c != null));
  return node;
}
export function svg(tag, attrs, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  Object.entries(attrs).forEach(([name, value]) => node.setAttribute(name, value));
  node.append(...children);
  return node;
}
export function icon(key) {
  const brand = ["facebook", "youtube"].includes(key);
  return svg(
    "svg",
    {
      class: "icon glyph-" + key,
      "aria-hidden": true,
      viewBox: "0 0 24 24",
      fill: brand ? "currentColor" : "none",
      stroke: brand ? "none" : "currentColor",
      "stroke-width": 1.8,
      "stroke-linecap": "round",
      "stroke-linejoin": "round",
    },
    svg("path", { d: paths[key] }),
  );
}
export function button(cls, handler, ...contents) {
  const btn = el("button", cls, ...contents);
  btn.type = "button";
  btn.onclick = handler;
  return btn;
}
export function link(url, cls, ...contents) {
  const a = el("a", cls, ...contents);
  a.href = url;
  if (url.startsWith("https://")) {
    a.target = "_blank";
    a.rel = "noopener noreferrer";
  }
  return a;
}
export function select(label, choices, selected, onchange) {
  const input = el("select");
  input.setAttribute("aria-label", label);
  for (const [id, name] of choices) input.add(new Option(name, id, false, id === selected));
  input.onchange = () => onchange(input.value);
  return el("div", "select", input, icon("down"));
}
export const empty = (title, desc) => el("div", "empty", el("strong", "", title), el("p", "sub", desc));
export const badge = (tone, text) => el("span", "badge " + tone, text);
export const num = (v) =>
  v == null || typeof v === "boolean" || String(v).trim() === "" || !Number.isFinite(+v) ? null : +v;
export const fmt = (v) => (num(v) == null ? "—" : Number(v).toLocaleString("en-US"));
export const date = (v) => (v && Number.isFinite(new Date(v).getTime()) ? new Date(v).getTime() : null);
export const list = (v) =>
  Array.isArray(v) ? v.filter((item) => item && typeof item === "object" && !Array.isArray(item)) : [];
export const byTime = (a, b) => a.time - b.time;
export function statusOf(row, time, complete) {
  const raw = String(row.status || "").toLowerCase();
  if (row.error || ["failed", "error", "failure"].includes(raw)) return "Error";
  if (["queued", "pending"].includes(raw)) return "Queued";
  if (time > Date.now()) return "Scheduled";
  return complete;
}
export function safeLink(url, host) {
  try {
    const u = new URL(url);
    if (u.protocol === "https:" && !u.username && !u.password && [host, "www." + host].includes(u.host))
      return u.href;
  } catch {}
  return "";
}
export function read(key) {
  try {
    return localStorage.getItem("automation." + key);
  } catch {
    return null;
  }
}
export function save(key, value) {
  try {
    localStorage.setItem("automation." + key, value);
  } catch {}
}
export const IST = "Asia/Kolkata";
export const zone = () => (read("zone") === "local" ? Intl.DateTimeFormat().resolvedOptions().timeZone : IST);
export const zoneName = () => (read("zone") === "local" ? "Local" : "IST");
const formats = new Map();
export function display(t, mode = "stamp", tz = zone()) {
  if (t == null) return "—";
  const options = {
    day: { month: "short", day: "numeric" },
    full: { weekday: "short", month: "short", day: "numeric", year: "numeric" },
    time: { hour: "numeric", minute: "2-digit" },
    precise: { hour: "numeric", minute: "2-digit", second: "2-digit" },
    axis: { month: "short", day: "numeric", hour: "numeric" },
    stamp: { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" },
    key: { year: "numeric", month: "2-digit", day: "2-digit" },
  };
  const id = mode + tz;
  if (!formats.has(id)) formats.set(id, new Intl.DateTimeFormat("en-US", { timeZone: tz, ...options[mode] }));
  return formats.get(id).format(t);
}
export function when(t) {
  if (!t) return "—";
  const day = display(t, "key");
  const name =
    day === display(Date.now(), "key")
      ? "Today"
      : day === display(Date.now() + 86400000, "key")
        ? "Tomorrow"
        : display(t, "day");
  return name + " · " + display(t, "time");
}
