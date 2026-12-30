#!/usr/bin/env python3
"""Shared helpers for detecting deleted/inaccessible Facebook Pages and purging their data.

Safety guarantees:
- Only treats explicit Meta deletion / access-loss errors (code 803, code 100/subcode 33,
  code 190 with subcode 492 or inaccessible/role-loss text) or absence from a successful
  /me/accounts response as confirmed removal.
- Never purges on network errors, 5xx responses, rate limits, or password-change (subcode 460).
- Writes JSON files atomically and only touches files that actually changed.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SCHEDULED_LOG = REPO_ROOT / "state" / "scheduled_log.json"
DEFAULT_REPLIED_LOG = REPO_ROOT / "state" / "replied_comments.json"
DEFAULT_STATS_HISTORY = REPO_ROOT / "state" / "stats_history.json"
DEFAULT_PAGE_STATS = REPO_ROOT / "state" / "page_stats.json"


def _redact(text: str, secrets: list[str] | None = None) -> str:
    cleaned = text or ""
    for secret in secrets or []:
        if secret and len(secret) >= 8:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    cleaned = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", cleaned)
    return cleaned


def is_page_deleted_or_inaccessible(
    code: int | None = None,
    subcode: int | None = None,
    message: str = "",
) -> bool:
    """Return True when Meta confirms a Page was deleted, deactivated, or lost access."""
    msg = str(message or "").lower()
    if code == 803:
        return True
    if code == 100 and (
        subcode == 33
        or "does not exist" in msg
        or "cannot be loaded" in msg
        or "has been deleted" in msg
    ):
        return True
    if code == 190 and (
        subcode == 492
        or "not accessible" in msg
        or "administrator, editor, or moderator" in msg
        or "no longer available" in msg
        or "has been deleted" in msg
    ):
        return True
    return False


def fetch_live_page_ids(
    session: Any,
    base: str,
    user_token: str,
    secrets: list[str] | None = None,
    max_pages: int = 10,
    timeout: int = 30,
) -> tuple[set[str] | None, str | None]:
    """Return the set of currently accessible Page IDs from /me/accounts, or (None, err)."""
    token = (user_token or "").strip()
    if not token:
        return None, None
    hide = [*(secrets or []), token]
    live_ids: set[str] = set()
    next_url: str | None = f"{base}/me/accounts"
    next_params: dict[str, Any] | None = {
        "fields": "id",
        "limit": 100,
        "access_token": token,
    }

    for _ in range(max_pages):
        if not next_url:
            break
        try:
            resp = session.get(next_url, params=next_params or {}, timeout=timeout)
            body = resp.json() if resp.content else {}
            if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
                err = body.get("error", {}) if isinstance(body, dict) else {}
                msg = _redact(str(err.get("message") or resp.text), hide)
                return None, f"HTTP {resp.status_code} (code={err.get('code')}): {msg}"
            for row in (body.get("data") or []):
                if isinstance(row, dict):
                    pid = str(row.get("id") or "").strip()
                    if pid:
                        live_ids.add(pid)
            paging = (body.get("paging") or {}) if isinstance(body, dict) else {}
            nxt = paging.get("next")
            next_url = str(nxt) if nxt else None
            next_params = None
        except Exception as exc:
            return None, _redact(str(exc), hide)

    return live_ids, None


def _matches_removed(entry: dict[str, Any], slots: set[str], page_ids: set[str]) -> bool:
    slot = str(entry.get("page_slot") or entry.get("slot") or "").strip()
    pid = str(entry.get("page_id") or "").strip()
    if slot and slot in slots:
        return True
    if pid and pid in page_ids:
        return True
    return False


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".purge_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def purge_pages_from_scheduled_log_data(
    data: dict[str, Any],
    slots: set[str],
    page_ids: set[str],
) -> int:
    rows = data.get("scheduled")
    if not isinstance(rows, list):
        return 0
    kept = [r for r in rows if not (isinstance(r, dict) and _matches_removed(r, slots, page_ids))]
    removed = len(rows) - len(kept)
    if removed:
        data["scheduled"] = kept
    return removed


def purge_pages_from_replied_log_data(
    data: dict[str, Any],
    slots: set[str],
    page_ids: set[str],
) -> tuple[int, int]:
    replied_removed = 0
    first_removed = 0

    replied = data.get("replied")
    if isinstance(replied, dict):
        kept_replied = {
            k: v
            for k, v in replied.items()
            if not (isinstance(v, dict) and _matches_removed(v, slots, page_ids))
        }
        replied_removed = len(replied) - len(kept_replied)
        if replied_removed:
            data["replied"] = kept_replied

    first_comments = data.get("first_comments")
    if isinstance(first_comments, dict):
        kept_first = {
            k: v
            for k, v in first_comments.items()
            if not (isinstance(v, dict) and _matches_removed(v, slots, page_ids))
        }
        first_removed = len(first_comments) - len(kept_first)
        if first_removed:
            data["first_comments"] = kept_first

    return replied_removed, first_removed


def _sum_metric(pages_map: dict[str, Any], key: str) -> int | None:
    vals = [
        int(v[key])
        for v in pages_map.values()
        if isinstance(v, dict) and isinstance(v.get(key), (int, float)) and not isinstance(v.get(key), bool)
    ]
    return sum(vals) if vals else None


def purge_pages_from_stats_history_data(
    data: dict[str, Any],
    slots: set[str],
) -> int:
    points = data.get("points")
    if not isinstance(points, list):
        return 0
    removed_entries = 0
    for pt in points:
        if not isinstance(pt, dict):
            continue
        pages_map = pt.get("pages")
        if not isinstance(pages_map, dict):
            continue
        kept_map = {k: v for k, v in pages_map.items() if k not in slots}
        diff = len(pages_map) - len(kept_map)
        if diff:
            removed_entries += diff
            pt["pages"] = kept_map
            pt["followers"] = _sum_metric(kept_map, "f")
            pt["likes"] = _sum_metric(kept_map, "l")
            pt["uploaded"] = _sum_metric(kept_map, "u")
            pt["scheduled"] = _sum_metric(kept_map, "s")
            pt["connected"] = sum(
                1
                for v in kept_map.values()
                if isinstance(v, dict) and any(v.get(k) is not None for k in ("f", "l", "u", "s"))
            )
    return removed_entries


def purge_pages_from_page_stats_data(
    data: dict[str, Any],
    slots: set[str],
    page_ids: set[str],
) -> int:
    pages = data.get("pages")
    if not isinstance(pages, list):
        return 0
    kept = [p for p in pages if not (isinstance(p, dict) and _matches_removed(p, slots, page_ids))]
    removed = len(pages) - len(kept)
    if not removed:
        return 0
    data["pages"] = kept
    totals = data.get("totals")
    if isinstance(totals, dict):
        totals["configured_pages"] = len(kept)
        totals["connected_pages"] = sum(1 for p in kept if p.get("status") in {"ok", "partial"})
        for key in ("followers_count", "likes_count", "videos_uploaded", "videos_scheduled"):
            vals = [
                int(p[key])
                for p in kept
                if isinstance(p.get(key), (int, float)) and not isinstance(p.get(key), bool)
            ]
            totals[key] = sum(vals) if vals else None
        next_cands = [
            (str(p.get("next_post_at")), p)
            for p in kept
            if p.get("next_post_at")
        ]
        next_cands.sort(key=lambda pair: pair[0])
        if next_cands:
            totals["next_post_at"] = next_cands[0][0]
            totals["next_post_page"] = {
                "slot": next_cands[0][1].get("slot"),
                "name": next_cands[0][1].get("name"),
            }
        else:
            totals["next_post_at"] = None
            totals["next_post_page"] = None
    return removed


def purge_deleted_pages_data(
    removed_pages: list[dict[str, Any]],
    *,
    scheduled_log_path: Path | None = DEFAULT_SCHEDULED_LOG,
    replied_log_path: Path | None = DEFAULT_REPLIED_LOG,
    stats_history_path: Path | None = DEFAULT_STATS_HISTORY,
    page_stats_path: Path | None = None,
) -> dict[str, int]:
    """Atomically purge all stored automation data for confirmed deleted/inaccessible Pages."""
    slots = {str(p.get("slot") or "").strip() for p in removed_pages if str(p.get("slot") or "").strip()}
    page_ids = {str(p.get("page_id") or "").strip() for p in removed_pages if str(p.get("page_id") or "").strip()}
    counts = {
        "scheduled_removed": 0,
        "replied_removed": 0,
        "first_comments_removed": 0,
        "history_entries_removed": 0,
        "page_stats_removed": 0,
    }
    if not slots and not page_ids:
        return counts

    if scheduled_log_path:
        sched_data = _read_json(scheduled_log_path)
        if sched_data is not None:
            n = purge_pages_from_scheduled_log_data(sched_data, slots, page_ids)
            if n:
                _write_json_atomic(scheduled_log_path, sched_data)
                counts["scheduled_removed"] = n

    if replied_log_path:
        rep_data = _read_json(replied_log_path)
        if rep_data is not None:
            rep_n, fc_n = purge_pages_from_replied_log_data(rep_data, slots, page_ids)
            if rep_n or fc_n:
                _write_json_atomic(replied_log_path, rep_data)
                counts["replied_removed"] = rep_n
                counts["first_comments_removed"] = fc_n

    if stats_history_path:
        hist_data = _read_json(stats_history_path)
        if hist_data is not None:
            hn = purge_pages_from_stats_history_data(hist_data, slots)
            if hn:
                _write_json_atomic(stats_history_path, hist_data)
                counts["history_entries_removed"] = hn

    if page_stats_path:
        ps_data = _read_json(page_stats_path)
        if ps_data is not None:
            pn = purge_pages_from_page_stats_data(ps_data, slots, page_ids)
            if pn:
                _write_json_atomic(page_stats_path, ps_data)
                counts["page_stats_removed"] = pn

    return counts
