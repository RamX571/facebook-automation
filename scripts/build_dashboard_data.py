#!/usr/bin/env python3
"""Build sanitized static JSON feeds for the GitHub Pages dashboard (`docs/data/`).

Reads:
- config/pages.json
- state/page_stats.json
- state/stats_history.json (updated append-only with latest snapshot)
- state/scheduled_log.json
- state/replied_comments.json

Writes (zero secrets, zero Drive folder IDs, zero raw tokens):
- state/stats_history.json
- docs/data/page_stats.json
- docs/data/stats_history.json
- docs/data/dashboard_feed.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = REPO_ROOT / "config" / "pages.json"
DEFAULT_STATS = REPO_ROOT / "state" / "page_stats.json"
DEFAULT_HISTORY = REPO_ROOT / "state" / "stats_history.json"
DEFAULT_SCHEDULED_LOG = REPO_ROOT / "state" / "scheduled_log.json"
DEFAULT_REPLIED_LOG = REPO_ROOT / "state" / "replied_comments.json"
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "data"

MAX_HISTORY_POINTS = 180
MAX_PAST_QUEUE_ITEMS = 30
MAX_ACTIVITY_ITEMS = 25


def clean_display_text(raw: Any, max_len: int | None = None) -> str:
    """Strip stray markdown formatting wrappers (backticks/asterisks) for clean UI copy."""
    text = str(raw or "").strip()
    # Strip stray metadata prefix sometimes present in source comments
    text = re.sub(
        r"^Deployment\s+Protocol:\s*Pin\s+immediately\s+after\s+publish[^.]*\.\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    # Strip wrapping backticks or markdown bold/italic markers at line edges
    text = text.replace("`", "")
    text = re.sub(r"\*{1,2}([^*\n]+)\*{1,2}", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    if max_len and len(text) > max_len:
        return text[: max_len - 1].rstrip() + "\u2026"
    return text


def build_fallback_page_url(page_cfg: dict[str, Any]) -> str | None:
    public_id = str(page_cfg.get("public_profile_id") or "").strip()
    page_id = str(page_cfg.get("page_id") or "").strip()
    name = str(page_cfg.get("name") or "").strip()
    if public_id:
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "Page"
        return f"https://www.facebook.com/people/{quote(slug)}/{quote(public_id)}/"
    if page_id:
        return f"https://www.facebook.com/{quote(page_id)}"
    return None


def read_json_safe(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".dash_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def to_int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def snapshot_from_stats(stats: dict[str, Any]) -> dict[str, Any] | None:
    """Compress a full page_stats.json payload into a compact history point."""
    generated_at = str(stats.get("generated_at") or "").strip()
    if not generated_at:
        return None
    totals = stats.get("totals") or {}
    per_page: dict[str, dict[str, int | None]] = {}
    for p in stats.get("pages") or []:
        slot = str(p.get("slot") or "").strip()
        if not slot:
            continue
        per_page[slot] = {
            "f": to_int_or_none(p.get("followers_count")),
            "l": to_int_or_none(p.get("likes_count")),
            "u": to_int_or_none(p.get("videos_uploaded")),
            "s": to_int_or_none(p.get("videos_scheduled")),
        }
    return {
        "t": generated_at,
        "followers": to_int_or_none(totals.get("followers_count")),
        "likes": to_int_or_none(totals.get("likes_count")),
        "uploaded": to_int_or_none(totals.get("videos_uploaded")),
        "scheduled": to_int_or_none(totals.get("videos_scheduled")),
        "connected": to_int_or_none(totals.get("connected_pages")),
        "pages": per_page,
    }


def merge_history_points(existing: list[dict[str, Any]], new_points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_ts: dict[str, dict[str, Any]] = {}
    for pt in [*existing, *new_points]:
        t = str(pt.get("t") or "").strip()
        if t:
            by_ts[t] = pt
    ordered = sorted(by_ts.values(), key=lambda item: item["t"])
    return ordered[-MAX_HISTORY_POINTS:]


def sanitize_pages_meta(
    cfg: dict[str, Any],
    active_stats_pages: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Strip Drive folder IDs and secret env var names, keeping only UI-safe metadata.

    When active_stats_pages is provided (including an empty list), it is treated as
    the authoritative list of live Pages so deleted/inaccessible Pages are excluded
    and newly auto-discovered Pages are automatically included.
    """
    cfg_pages = [p for p in (cfg.get("pages") or []) if isinstance(p, dict)]
    cfg_by_slot = {str(p.get("slot") or "").strip(): p for p in cfg_pages if str(p.get("slot") or "").strip()}
    cfg_by_id = {str(p.get("page_id") or "").strip(): p for p in cfg_pages if str(p.get("page_id") or "").strip()}
    default_type = str(cfg.get("default_type") or "reel")

    if active_stats_pages is None:
        out: list[dict[str, Any]] = []
        for p in cfg_pages:
            slot = str(p.get("slot") or "").strip()
            if not slot:
                continue
            out.append(
                {
                    "slot": slot,
                    "name": str(p.get("name") or slot).strip(),
                    "page_id": str(p.get("page_id") or "").strip() or None,
                    "enabled": bool(p.get("enabled", True)),
                    "auto_discovered": False,
                    "default_type": str(p.get("default_type") or default_type),
                    "schedule_times": [str(t) for t in (p.get("schedule_times") or [])],
                    "schedule_times_note": clean_display_text(p.get("schedule_times_note")),
                    "page_url": build_fallback_page_url(p),
                }
            )
        return out

    out = []
    seen_slots: set[str] = set()
    for sp in active_stats_pages:
        if not isinstance(sp, dict):
            continue
        slot = str(sp.get("slot") or "").strip()
        if not slot or slot in seen_slots:
            continue
        seen_slots.add(slot)
        pid = str(sp.get("page_id") or "").strip()
        cp = (cfg_by_id.get(pid) if pid else None) or cfg_by_slot.get(slot) or {}
        sched_times = sp.get("schedule_times") if isinstance(sp.get("schedule_times"), list) else cp.get("schedule_times")
        out.append(
            {
                "slot": slot,
                "name": str(sp.get("name") or cp.get("name") or slot).strip(),
                "page_id": pid or str(cp.get("page_id") or "").strip() or None,
                "enabled": sp["enabled"] if isinstance(sp.get("enabled"), bool) else bool(cp.get("enabled", True)),
                "auto_discovered": bool(sp.get("auto_discovered", False)),
                "default_type": str(cp.get("default_type") or default_type),
                "schedule_times": [str(t) for t in (sched_times or [])],
                "schedule_times_note": clean_display_text(cp.get("schedule_times_note")),
                "page_url": str(sp.get("page_url") or "").strip() or build_fallback_page_url(cp or sp),
            }
        )
    return out


def parse_unix_ts(row: dict[str, Any]) -> int:
    raw = row.get("scheduled_publish_time")
    if isinstance(raw, (int, float)):
        return int(raw)
    iso = str(row.get("scheduled_time_local") or row.get("scheduled_at_utc") or "").strip()
    if iso:
        try:
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return int(dt.astimezone(timezone.utc).timestamp())
        except ValueError:
            pass
    return 0


def build_queue_items(
    scheduled_log: dict[str, Any],
    page_names: dict[str, str],
    now_ts: int,
    active_slots: set[str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Split logged Reels into all upcoming + latest recent published items, without Drive IDs."""
    raw_items = scheduled_log.get("scheduled") if isinstance(scheduled_log, dict) else []
    if not isinstance(raw_items, list):
        raw_items = []

    upcoming: list[dict[str, Any]] = []
    past: list[dict[str, Any]] = []
    thumb_ok = 0
    by_type: Counter[str] = Counter()
    total_active = 0

    for row in raw_items:
        if not isinstance(row, dict):
            continue
        slot = str(row.get("page_slot") or "").strip()
        if active_slots is not None and slot not in active_slots:
            continue
        total_active += 1
        ts = parse_unix_ts(row)
        if ts <= 0:
            continue
        vtype = str(row.get("video_type") or "reel").strip().lower()
        thumb_status = str(row.get("thumbnail_status") or "unknown").strip().lower()
        if thumb_status == "uploaded":
            thumb_ok += 1
        by_type[vtype] += 1
        item = {
            "slot": slot,
            "page_name": page_names.get(slot, slot or "Page"),
            "title": clean_display_text(row.get("title") or row.get("file_name") or "Untitled Reel", max_len=160),
            "label": clean_display_text(row.get("subfolder_name") or "", max_len=48) or None,
            "video_type": vtype,
            "fb_video_id": str(row.get("fb_video_id") or "").strip() or None,
            "scheduled_publish_time": ts,
            "scheduled_time_local": str(row.get("scheduled_time_local") or "").strip() or None,
            "thumbnail_status": thumb_status,
            "is_future": ts >= now_ts,
        }
        if ts >= now_ts:
            upcoming.append(item)
        else:
            past.append(item)

    upcoming.sort(key=lambda x: x["scheduled_publish_time"])
    past.sort(key=lambda x: x["scheduled_publish_time"], reverse=True)
    combined = upcoming + past[:MAX_PAST_QUEUE_ITEMS]

    summary = {
        "total_logged": total_active,
        "upcoming_count": len(upcoming),
        "published_logged_count": len(past),
        "thumbnail_uploaded_count": thumb_ok,
        "by_type": dict(by_type),
    }
    return combined, summary


def build_engagement_summary(
    replied_log: dict[str, Any],
    page_names: dict[str, str],
    active_slots: set[str] | None = None,
) -> dict[str, Any]:
    """Summarize automated comment replies & first comments without exposing user/comment IDs."""
    replied_map = replied_log.get("replied") if isinstance(replied_log, dict) else {}
    first_map = replied_log.get("first_comments") if isinstance(replied_log, dict) else {}
    if not isinstance(replied_map, dict):
        replied_map = {}
    if not isinstance(first_map, dict):
        first_map = {}

    by_page: dict[str, dict[str, int]] = {}
    events: list[dict[str, Any]] = []
    replies_total = 0
    first_total = 0

    def ensure_slot(slot: str) -> dict[str, int]:
        if slot not in by_page:
            by_page[slot] = {"replies": 0, "first_comments": 0}
        return by_page[slot]

    for entry in replied_map.values():
        if not isinstance(entry, dict):
            continue
        slot = str(entry.get("page_slot") or "").strip()
        if active_slots is not None and slot not in active_slots:
            continue
        replies_total += 1
        if slot:
            ensure_slot(slot)["replies"] += 1
        events.append(
            {
                "kind": "reply",
                "slot": slot,
                "page_name": page_names.get(slot, slot or "Page"),
                "at": str(entry.get("replied_at") or "").strip() or None,
                "preview": clean_display_text(entry.get("reply") or "", max_len=140),
            }
        )

    for entry in first_map.values():
        if not isinstance(entry, dict):
            continue
        slot = str(entry.get("page_slot") or "").strip()
        if active_slots is not None and slot not in active_slots:
            continue
        first_total += 1
        if slot:
            ensure_slot(slot)["first_comments"] += 1
        events.append(
            {
                "kind": "first_comment",
                "slot": slot,
                "page_name": page_names.get(slot, slot or "Page"),
                "at": str(entry.get("posted_at") or "").strip() or None,
                "preview": clean_display_text(entry.get("comment_preview") or "", max_len=140),
            }
        )

    events = [e for e in events if e["at"]]
    events.sort(key=lambda e: e["at"], reverse=True)

    return {
        "replies_total": replies_total,
        "first_comments_total": first_total,
        "by_page": by_page,
        "recent_activity": events[:MAX_ACTIVITY_ITEMS],
    }


def build_all(
    config_path: Path = DEFAULT_CONFIG,
    stats_path: Path = DEFAULT_STATS,
    history_path: Path = DEFAULT_HISTORY,
    scheduled_log_path: Path = DEFAULT_SCHEDULED_LOG,
    replied_log_path: Path = DEFAULT_REPLIED_LOG,
    out_dir: Path = DEFAULT_OUT_DIR,
    now_ts: int | None = None,
) -> dict[str, Any]:
    now_ts = int(datetime.now(timezone.utc).timestamp()) if now_ts is None else int(now_ts)
    cfg = read_json_safe(config_path, {})
    stats = read_json_safe(stats_path, {})
    raw_history = read_json_safe(history_path, {"schema_version": 1, "points": []})
    scheduled_log = read_json_safe(scheduled_log_path, {"scheduled": []})
    replied_log = read_json_safe(replied_log_path, {"replied": {}, "first_comments": {}})

    existing_points = raw_history.get("points") if isinstance(raw_history, dict) else []
    if not isinstance(existing_points, list):
        existing_points = []
    latest_pt = snapshot_from_stats(stats) if isinstance(stats, dict) else None
    points = merge_history_points(existing_points, [latest_pt] if latest_pt else [])

    history_payload = {
        "schema_version": 1,
        "updated_at": datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "points": points,
    }

    active_stats_pages = (
        stats["pages"]
        if isinstance(stats, dict) and isinstance(stats.get("pages"), list)
        else None
    )
    pages_meta = sanitize_pages_meta(cfg if isinstance(cfg, dict) else {}, active_stats_pages=active_stats_pages)
    active_slots = {p["slot"] for p in pages_meta} if active_stats_pages is not None else None
    page_names = {p["slot"]: p["name"] for p in pages_meta}
    # Also include latest names from stats payload if present
    for p in active_stats_pages or []:
        if isinstance(p, dict) and p.get("slot") and p.get("name"):
            page_names[str(p["slot"])] = str(p["name"]).strip()

    queue, queue_summary = build_queue_items(scheduled_log, page_names, now_ts, active_slots=active_slots)
    engagement = build_engagement_summary(replied_log, page_names, active_slots=active_slots)

    raw_discovery = stats.get("discovery") if isinstance(stats, dict) and isinstance(stats.get("discovery"), dict) else None
    discovery_meta = (
        {
            "mode": str(raw_discovery.get("mode") or "page_secrets"),
            "status": str(raw_discovery.get("status") or "not_configured"),
            "discovered_count": to_int_or_none(raw_discovery.get("discovered_count")) or 0,
            "removed_count": to_int_or_none(raw_discovery.get("removed_count")) or 0,
        }
        if raw_discovery
        else None
    )

    feed_payload: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        "timezone": str((cfg or {}).get("timezone") or "Asia/Kolkata"),
        "graph_api_version": str((cfg or {}).get("graph_api_version") or "v27.0"),
        "schedule_cadence": {
            "stats_sync": "Every 30 minutes",
            "video_scheduler": "Twice daily (08:00 & 20:00 IST)",
            "comment_agent": "Every 15 minutes",
        },
        "pages_meta": pages_meta,
        "queue_summary": queue_summary,
        "queue": queue,
        "engagement": engagement,
    }
    if discovery_meta is not None:
        feed_payload["discovery"] = discovery_meta

    write_json_atomic(history_path, history_payload)
    out_dir.mkdir(parents=True, exist_ok=True)
    if isinstance(stats, dict) and stats:
        # Deleted/deactivated Pages must never be shown on the dashboard:
        # drop removed_pages entirely and keep only live, enabled Pages.
        public_stats = dict(stats)
        public_stats.pop("removed_pages", None)
        if isinstance(public_stats.get("pages"), list):
            public_stats["pages"] = [
                pg for pg in public_stats["pages"]
                if isinstance(pg, dict)
                and pg.get("enabled", True)
                and str(pg.get("status") or "").lower() not in {"deleted", "deactivated", "removed", "unavailable"}
                and not pg.get("deleted")
            ]
        write_json_atomic(out_dir / "page_stats.json", public_stats)
    write_json_atomic(out_dir / "stats_history.json", history_payload)
    write_json_atomic(out_dir / "dashboard_feed.json", feed_payload)

    return {
        "history_points": len(points),
        "queue_items": len(queue),
        "upcoming": queue_summary["upcoming_count"],
        "replies": engagement["replies_total"],
        "first_comments": engagement["first_comments_total"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build sanitized dashboard JSON feeds under docs/data/.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--stats", type=Path, default=DEFAULT_STATS)
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY)
    parser.add_argument("--scheduled-log", type=Path, default=DEFAULT_SCHEDULED_LOG)
    parser.add_argument("--replied-log", type=Path, default=DEFAULT_REPLIED_LOG)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args(argv)

    summary = build_all(
        config_path=args.config,
        stats_path=args.stats,
        history_path=args.history,
        scheduled_log_path=args.scheduled_log,
        replied_log_path=args.replied_log,
        out_dir=args.out_dir,
    )
    print(
        f"Built dashboard feeds: history={summary['history_points']} pts, "
        f"queue={summary['queue_items']} ({summary['upcoming']} upcoming), "
        f"replies={summary['replies']}, first_comments={summary['first_comments']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
