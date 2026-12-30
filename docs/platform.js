import { num, date, list, byTime, statusOf, safeLink } from "./ui.js";

export const site = {
  platform: "facebook",
  title: "Command Center",
  noun: "Pages",
  audience: "Followers",
  completed: "Published",
  files: { stats: "page_stats", history: "stats_history", feed: "dashboard_feed" },
  valid: {
    stats: (d) => Array.isArray(d.pages),
    history: (d) => Array.isArray(d.points),
    feed: (d) => Array.isArray(d.queue),
  },
  workflows: [
    ["Video scheduler", "schedule_videos.yml", "video_scheduler"],
    ["Page statistics", "collect_stats.yml", "stats_sync"],
    ["Comment replies", "comment_reply.yml", "comment_agent"],
  ],
};
export function model({ stats, history, feed }) {
  const totals = stats?.totals;
  const meta = list(feed?.pages_meta);
  const pages = list(stats?.pages);
  const hasStatsPages = Array.isArray(stats?.pages);
  const slots = [...new Set((hasStatsPages ? pages : meta).map((p) => p.slot).filter(Boolean))];
  const activeSlots = new Set(slots);
  const accounts = slots.map((slot) => {
    const m = meta.find((p) => p.slot === slot);
    const p = pages.find((p) => p.slot === slot) ?? {};
    const id = String(p.page_id || m?.page_id || "");
    return {
      id,
      key: slot,
      name: String(p.name || m?.name || slot).trim(),
      handle: p.username ? "@" + p.username : "",
      url:
        safeLink(m?.page_url, "facebook.com") ||
        safeLink(p.page_url, "facebook.com") ||
        (/^\d+$/.test(id) ? "https://www.facebook.com/" + id : ""),
      slots: p.schedule_times?.length ? p.schedule_times : m?.schedule_times,
      audience: num(p.followers_count),
      uploaded: num(p.videos_uploaded),
      scheduled: num(p.videos_scheduled),
      likes: num(p.likes_count),
      state:
        p.enabled === false
          ? "Disabled"
          : {
              ok: "Connected",
              partial: "Partial",
              error: "Error",
              missing_credentials: "Missing credentials",
            }[p.status] || "Unknown",
      error: p.error,
      next: date(p.next_post_at),
    };
  });
  const videos = list(feed?.queue)
    .filter((v) => !hasStatsPages || activeSlots.has(v.slot))
    .map((v) => {
      const id = String(v.fb_video_id || "");
      const time = date(num(v.scheduled_publish_time) * 1000) || date(v.scheduled_time_local);
      const reel = v.video_type === "reel";
      return {
        id,
        time,
        key: v.slot,
        name: v.page_name || accounts.find((a) => a.key === v.slot)?.name || "—",
        type: reel ? "Reel" : v.video_type === "video" ? "Long" : "—",
        title: v.title || v.label || id || "Untitled",
        status: statusOf(v, time, time ? "Live" : "Unknown"),
        cover: v.thumbnail_status,
        label: v.label,
        url: /^\d+$/.test(id) ? "https://www.facebook.com/" + (reel ? "reel/" : "watch/?v=") + id : "",
      };
    });
  // Graph counts cover the complete snapshot. The feed only includes a subset of past posts.
  const points = list(history?.points)
    .map((p) => ({
      time: date(p.t),
      uploaded: num(p.uploaded),
      scheduled: num(p.scheduled),
      audience: num(p.followers),
      likes: num(p.likes),
    }))
    .filter((p) => p.time)
    .sort(byTime);
  const upcoming = videos.filter((v) => v.status === "Scheduled").sort(byTime);
  for (const a of accounts) {
    if (a.next > Date.now() && !upcoming.some((v) => v.time === a.next && v.key === a.key)) {
      upcoming.push({ time: a.next, key: a.key, name: a.name, title: "Scheduled post · Meta snapshot" });
    }
  }
  return {
    accounts,
    videos,
    upcoming: upcoming.sort(byTime),
    points,
    updated: date(stats?.generated_at) || date(feed?.generated_at),
    connected: num(totals?.connected_pages),
    configured: num(totals?.configured_pages),
    uploaded: num(totals?.videos_uploaded),
    scheduled: num(totals?.videos_scheduled),
    audience: num(totals?.followers_count),
    likes: num(totals?.likes_count),
    engagement: feed?.engagement,
    queue: feed?.queue_summary,
    cadence: feed?.schedule_cadence,
    feedTime: date(feed?.generated_at),
  };
}
