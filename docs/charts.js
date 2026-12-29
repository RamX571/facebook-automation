import { el, svg, empty, display, fmt, select, zone } from "./ui.js";
import { avatar } from "./photos.js";
import { site } from "./platform.js";

const yt = site.platform === "youtube";
const first = "var(--plot)",
  second = "var(--gold)";
const modes = yt
  ? [
      ["daily", "Daily activity"],
      ["uploaded", "Uploads"],
      ["share", "By channel"],
    ]
  : [
      ["trend", "Video trends"],
      ["audience", "Followers"],
      ["likes", "Page likes"],
      ["slots", "Schedule"],
      ["share", "By page"],
    ];
let mode = modes[0][0];
const line = (x1, y1, x2, y2, attrs) => svg("line", { x1, y1, x2, y2, ...attrs });
const text = (x, y, label, anchor = "middle") => svg("text", { x, y, "text-anchor": anchor }, label);
const dot = (cx, cy, fill, r) =>
  svg("circle", { cx, cy, r, fill, stroke: "var(--panel)", "stroke-width": 2 });
function gradient(id, color) {
  return svg(
    "linearGradient",
    { id, x1: 0, y1: 0, x2: 0, y2: 1 },
    svg("stop", { offset: 0, "stop-color": color, "stop-opacity": 0.32 }),
    svg("stop", { offset: 1, "stop-color": color, "stop-opacity": 0.01 }),
  );
}
// Horizontal tangents at turns keep the curve within the measured values.
function curve(coords) {
  let d = "";
  coords.forEach(([x, y], i) => {
    if (!i) {
      d = "M" + x + "," + y;
      return;
    }
    const [px, py] = coords[i - 1],
      len = (x - px) * 0.38;
    const slope = (j) => {
      if (j === 0 || j === coords.length - 1) return 0;
      const [a, b] = coords[j - 1],
        [c, e] = coords[j],
        [f, g] = coords[j + 1];
      if (c === a || c === f) return 0;
      const u = (e - b) / (c - a),
        v = (g - e) / (f - c);
      return u * v > 0 ? (2 * u * v) / (u + v) : 0;
    };
    d += " C" + [px + len, py + len * slope(i - 1), x - len, y - len * slope(i), x, y].join(" ");
  });
  return d;
}
export function spark(points, key, color) {
  const values = points.slice(-14).map((p) => p[key]);
  if (values.length < 3 || values.some((v) => v == null)) return null;
  const max = Math.max(...values),
    min = Math.min(...values);
  if (max === min) return null;
  const xy = values.map((n, i) => [(i * 92) / (values.length - 1) + 2, 33 - ((n - min) * 28) / (max - min)]);
  const path = curve(xy);
  return svg(
    "svg",
    { viewBox: "0 0 96 42", class: "spark", "aria-hidden": true },
    gradient("mini" + key, color),
    svg("path", { d: path + " L94 42 H2Z", fill: "url(#mini" + key + ")" }),
    svg("path", { d: path, stroke: color, "stroke-width": 2, fill: "none", "stroke-linecap": "round" }),
  );
}
function daily(data) {
  const reference = yt
    ? Math.max(0, ...data.videos.flatMap((v) => [v.recorded || 0, v.published || 0]))
    : Date.now();
  if (!reference || !data.videos.length) return [];
  // Use calendar dates rather than 24-hour offsets across daylight saving changes.
  const [month, day, year] = display(reference, "key").split("/").map(Number);
  return Array.from({ length: 7 }, (_, i) => {
    const d = day + i - (yt ? 6 : 0);
    const time =
      zone() === "Asia/Kolkata"
        ? Date.UTC(year, month - 1, d, 6, 30)
        : new Date(year, month - 1, d, 12).getTime();
    const matches = (d) => d && display(d, "key") === display(time, "key");
    return {
      time,
      uploaded: data.videos.filter((v) => matches(v.recorded)).length,
      scheduled: yt
        ? data.videos.filter((v) => matches(v.published)).length
        : data.upcoming.filter((v) => matches(v.time)).length,
    };
  });
}
function chartData(data) {
  const uploaded = ["uploaded", yt ? "Upload log" : "Published", first];
  const scheduled = ["scheduled", yt ? "Publish slots" : "Scheduled", second];
  switch (mode) {
    case "trend":
      return [data.points, [uploaded, scheduled]];
    case "daily":
      return [daily(data), [uploaded, scheduled], true];
    case "slots":
      return [daily(data), [scheduled], true];
    case "uploaded":
      return [data.points, [["uploaded", "Logged uploads", first]]];
    default:
      return [data.points, [[mode, mode === "likes" ? "Page likes" : "Followers", first]]];
  }
}
function legend(series) {
  return el(
    "div",
    "legend",
    ...series.map(([, name, color]) => {
      const key = el("span", "", name);
      key.style.setProperty("--key", color);
      return key;
    }),
  );
}
export function distribution(data) {
  const accounts = data.accounts
    .slice()
    .sort((a, b) => b.uploaded + b.scheduled - (a.uploaded + a.scheduled));
  if (!accounts.length) return empty("No accounts", "The feed has no account records.");
  const max = Math.max(1, ...accounts.map((a) => a.uploaded + a.scheduled));
  return el(
    "div",
    "bars",
    legend([
      ["", site.completed, first],
      ["", "Scheduled", second],
    ]),
    ...accounts.map((a) => {
      const track = el("div", "track");
      for (const k of ["uploaded", "scheduled"]) {
        const bar = el("div", k);
        bar.style.width = ((a[k] || 0) * 100) / max + "%";
        track.append(bar);
      }
      const more = el(
        "span",
        "bar-tip",
        fmt(a.uploaded) + " " + site.completed.toLowerCase() + " · " + fmt(a.scheduled) + " scheduled",
      );
      const row = el(
        "div",
        "bar",
        el(
          "div",
          "row",
          el("span", "account-line", avatar(a), el("strong", "", a.name)),
          el("span", "mono", fmt(a.uploaded), " / ", fmt(a.scheduled)),
        ),
        track,
        more,
      );
      row.tabIndex = 0;
      row.onclick = () => row.focus();
      return row;
    }),
  );
}
function plot(data, target) {
  const [points, series, bars] = chartData(data);
  const values = series.flatMap(([k]) => points.map((p) => p[k]).filter((v) => v != null));
  if (!values.length) {
    target.replaceChildren(empty("No history yet", "This chart needs at least one recorded value."));
    return;
  }
  const stage = el("div", "plot");
  target.replaceChildren(legend(series), stage);
  function draw() {
    const w = stage.clientWidth,
      h = stage.clientHeight;
    if (!w || !h) return;
    const min = Math.min(...values),
      max = Math.max(...values);
    const ticks = Math.max(1, Math.min(4, bars ? max : Math.max(2, max - min)));
    const interval = Math.max(1, Math.ceil(((bars ? max : max - min) || 1) / ticks));
    const low = bars ? 0 : Math.max(0, Math.floor((min + max - ticks * interval) / 2));
    const left = 16 + String(fmt(low + ticks * interval)).length * 8,
      right = w - 13,
      bottom = h - 33,
      top = 12;
    const width = right - left,
      count = points.length,
      step = width / count;
    const timeSpan = points.at(-1).time - points[0].time;
    const x = (i) =>
      bars
        ? left + step * (i + 0.5)
        : left +
          width *
            (timeSpan ? (points[i].time - points[0].time) / timeSpan : count === 1 ? 0.5 : i / (count - 1));
    const y = (n) => bottom - ((bottom - top) * (n - low)) / (ticks * interval);
    const root = svg("svg", { width: w, height: h, "aria-hidden": true });
    for (let n = 0; n <= ticks; n++) {
      const v = low + n * interval;
      root.append(
        text(left - 11, y(v) + 4, fmt(v), "end"),
        line(left, y(v), right, y(v), { stroke: "var(--line)", "stroke-dasharray": "4 5" }),
      );
    }
    let last = -100;
    const label = (i) =>
      display(
        points[i].time,
        bars ? "day" : timeSpan < 60000 ? "precise" : timeSpan < 86400000 ? "time" : "axis",
      );
    const gap = bars ? 48 : timeSpan < 60000 ? 85 : timeSpan < 86400000 ? 70 : 100;
    for (let i = 0; i < count; i++) {
      const pos = bars
        ? Math.max(23, Math.min(w - 23, x(i)))
        : Math.max(left + 12, Math.min(right - 32, x(i)));
      if (i !== count - 1 && (pos - last < gap || pos > right - gap - (bars ? 0 : 24))) continue;
      if (i === count - 1 && pos - last < gap - 10) continue;
      root.append(text(pos, h - 6, label(i)));
      last = pos;
    }
    series.forEach(([key, , color], j) => {
      if (bars) {
        const size = Math.min(34, step * 0.32);
        points.forEach((p, i) => {
          if (p[key])
            root.append(
              svg("rect", {
                x: x(i) - size / 2 + (j - (series.length - 1) / 2) * (size + 3),
                y: y(p[key]),
                rx: 4,
                width: size,
                height: bottom - y(p[key]),
                fill: color,
              }),
            );
        });
        return;
      }
      const coords = points.flatMap((p, i) => (p[key] == null ? [] : [[x(i), y(p[key])]]));
      if (!coords.length) return;
      const path = curve(coords);
      if (!j)
        root.append(
          gradient("area", color),
          svg("path", {
            d: path + " L" + coords.at(-1)[0] + " " + bottom + " H" + coords[0][0] + "Z",
            fill: "url(#area)",
          }),
        );
      root.append(
        svg("path", {
          d: path,
          stroke: color,
          "stroke-width": 2.6,
          "stroke-linecap": "round",
          "stroke-dasharray": j ? "6 6" : "none",
          fill: "none",
        }),
      );
      coords.forEach(([cx, cy], i) => {
        if (coords.length < 18 || i === coords.length - 1) root.append(dot(cx, cy, color, 4.3));
      });
    });
    const cursor = svg("g", {});
    root.append(cursor);
    const tip = el("div", "tooltip");
    tip.hidden = true;
    // One accessible slider instead of a tiny focus target for every sample.
    const slider = el("input", "scrub");
    slider.type = "range";
    slider.min = 0;
    slider.max = count - 1;
    slider.value = count - 1;
    slider.setAttribute("aria-label", "Explore chart values");
    stage.replaceChildren(root, slider, tip);
    function show(i) {
      const p = points[i],
        title =
          mode === "uploaded"
            ? display(p.time, "day") + " · " + display(p.time, "precise")
            : display(p.time, bars ? "full" : "stamp");
      const values = series.map(([key, label]) => label + " " + fmt(p[key]));
      tip.replaceChildren(el("strong", "", title), ...values.map((value) => el("div", "", value)));
      slider.value = i;
      slider.setAttribute("aria-valuetext", [title, ...values].join(", "));
      tip.hidden = false;
      tip.style.left = Math.min(Math.max(0, x(i) - tip.offsetWidth / 2), w - tip.offsetWidth) + "px";
      cursor.replaceChildren(
        line(x(i), top, x(i), bottom, { stroke: "var(--muted)", "stroke-dasharray": "3 3" }),
      );
      if (!bars)
        series.forEach(([key, , color]) => {
          if (p[key] != null) cursor.append(dot(x(i), y(p[key]), color, 5.5));
        });
    }
    function hide() {
      tip.hidden = true;
      cursor.replaceChildren();
    }
    slider.oninput = slider.onfocus = () => show(+slider.value);
    slider.onkeydown = (e) => {
      if (e.key === "Escape") hide();
    };
    slider.onblur = hide;
    function point(e) {
      const offset = e.clientX - slider.getBoundingClientRect().left;
      let i = 0;
      for (let n = 1; n < count; n++) if (Math.abs(x(n) - offset) < Math.abs(x(i) - offset)) i = n;
      show(i);
    }
    slider.onpointermove = point;
    slider.onpointerdown = (e) => {
      e.preventDefault();
      slider.focus({ preventScroll: true });
      point(e);
    };
    slider.onpointerleave = (e) => {
      if (e.pointerType === "mouse") hide();
    };
    show(count - 1);
    hide();
  }
  draw();
  const observer = new ResizeObserver(draw);
  observer.observe(stage);
  return () => observer.disconnect();
}
let disconnect;
export function clearChart() {
  disconnect?.();
  disconnect = null;
}
export function chart(data) {
  const body = el("div", "chart-body");
  function redraw() {
    clearChart();
    if (mode === "share") body.replaceChildren(distribution(data));
    else disconnect = plot(data, body);
  }
  const picker = select("Chart metric", modes, mode, (id) => {
    mode = id;
    redraw();
  });
  const panel = el(
    "section",
    "panel chart",
    el("div", "row", el("h2", "", "Publishing activity"), picker),
    body,
  );
  requestAnimationFrame(() => {
    if (panel.isConnected) redraw();
  });
  return panel;
}
