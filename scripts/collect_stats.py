#!/usr/bin/env python3
"""Read-only Meta Graph API v27.0 stats collector for the Facebook Automation dashboard.

Collects per-Page counts (followers, likes, videos uploaded, videos scheduled, next post)
from config/pages.json and writes state/page_stats.json.

Safety guarantees:
- Strictly read-only HTTP GET calls; never publishes, schedules, edits, or deletes on Facebook.
- Never prints, logs, or writes any access token, App Secret, or credential to disk.
- Uses JSON null when a metric cannot be retrieved (never fabricates zero or placeholder values).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "pages.json"
DEFAULT_OUTPUT_PATH = REPO_ROOT / "state" / "page_stats.json"
DEFAULT_GRAPH_VERSION = "v27.0"
DEFAULT_REPO = "RamX571/facebook-automation"
DEFAULT_TIMEZONE = "Asia/Kolkata"


def redact(text: str, secrets: list[str] | None = None) -> str:
    """Mask tokens and secret strings before writing to stdout or JSON error fields."""
    cleaned = text or ""
    for secret in secrets or []:
        if secret and len(secret) >= 8:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    cleaned = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", cleaned)
    return cleaned


def parse_meta_timestamp(raw: Any) -> int | None:
    """Parse Meta Unix timestamp (int/digit string) or ISO-8601 string to Unix UTC seconds."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        return int(raw)
    value = str(raw).strip()
    if value.isdigit():
        return int(value)
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.astimezone(timezone.utc).timestamp())
    except ValueError:
        return None


def unix_to_iso_utc(ts: int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


def to_int_or_none(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def build_fallback_page_url(page_cfg: dict[str, Any], page_id: str) -> str | None:
    """Return a public Facebook Page URL derived from config metadata."""
    public_id = str(page_cfg.get("public_profile_id") or "").strip()
    name = str(page_cfg.get("name") or "").strip()
    if public_id:
        slug = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-") or "Page"
        return f"https://www.facebook.com/people/{quote(slug)}/{quote(public_id)}/"
    if page_id:
        return f"https://www.facebook.com/{quote(page_id)}"
    return None


def _api_get_json(
    session: Any,
    url: str,
    params: dict[str, Any],
    secrets: list[str],
    timeout: int = 30,
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        resp = session.get(url, params=params, timeout=timeout)
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
            err = body.get("error", {}) if isinstance(body, dict) else {}
            code = err.get("code")
            msg = redact(str(err.get("message") or resp.text), secrets)
            return None, f"HTTP {resp.status_code} (code={code}): {msg}"
        if not isinstance(body, dict):
            return None, "Unexpected non-object response from Meta API."
        return body, None
    except Exception as exc:
        return None, redact(str(exc), secrets)


def fetch_paginated(
    session: Any,
    url: str,
    params: dict[str, Any],
    secrets: list[str],
    max_pages: int = 10,
    timeout: int = 30,
) -> tuple[list[dict[str, Any]] | None, str | None]:
    """Read paginated Graph API results via cursor URLs. Returns (rows, error)."""
    rows: list[dict[str, Any]] = []
    next_url: str | None = url
    next_params: dict[str, Any] | None = dict(params)

    for _ in range(max_pages):
        if not next_url:
            break
        data, err = _api_get_json(session, next_url, next_params or {}, secrets, timeout=timeout)
        if err:
            return None, err
        batch = (data or {}).get("data")
        if isinstance(batch, list):
            rows.extend(item for item in batch if isinstance(item, dict))
        paging = (data or {}).get("paging") or {}
        next_link = paging.get("next")
        next_url = str(next_link) if next_link else None
        next_params = None  # Meta paging.next already includes cursor & query params

    return rows, None


def collect_page_stats(
    session: Any,
    base: str,
    page_cfg: dict[str, Any],
    secrets: list[str],
    now_ts: int,
) -> dict[str, Any]:
    """Collect read-only statistics for a single configured Facebook Page."""
    slot = str(page_cfg.get("slot") or "")
    name_fallback = str(page_cfg.get("name") or slot).strip()
    page_id_env = str(page_cfg.get("page_id_env") or "")
    token_env = str(page_cfg.get("token_env") or "")
    page_id = os.environ.get(page_id_env, "").strip() or str(page_cfg.get("page_id") or "").strip()
    token = os.environ.get(token_env, "").strip()
    enabled = bool(page_cfg.get("enabled", True))

    record: dict[str, Any] = {
        "slot": slot,
        "name": name_fallback,
        "page_id": page_id or None,
        "enabled": enabled,
        "status": "missing_credentials",
        "username": None,
        "category": None,
        "page_url": build_fallback_page_url(page_cfg, page_id),
        "followers_count": None,
        "likes_count": None,
        "videos_uploaded": None,
        "videos_scheduled": None,
        "next_post_at": None,
        "schedule_times": list(page_cfg.get("schedule_times") or []),
        "error": None,
        "field_errors": {},
    }

    if not page_id or not token:
        record["error"] = "Missing Page ID or token secret in workflow environment."
        return record

    # 1. Profile metrics (followers_count, fan_count / likes, category, link, username)
    profile, prof_err = _api_get_json(
        session,
        f"{base}/{page_id}",
        {
            "fields": "id,name,username,category,link,fan_count,followers_count",
            "access_token": token,
        },
        secrets,
    )
    if prof_err:
        record["field_errors"]["profile"] = prof_err
    elif profile:
        raw_name = str(profile.get("name") or "").strip()
        if raw_name:
            record["name"] = raw_name
        record["username"] = str(profile.get("username") or "").strip() or None
        record["category"] = str(profile.get("category") or "").strip() or None
        link = str(profile.get("link") or "").strip()
        if link.startswith(("https://", "http://")):
            record["page_url"] = link
        record["followers_count"] = to_int_or_none(profile.get("followers_count"))
        record["likes_count"] = to_int_or_none(profile.get("fan_count"))

    # 2. Published videos / Reels count via paginated /{page_id}/videos
    videos, vid_err = fetch_paginated(
        session,
        f"{base}/{page_id}/videos",
        {
            "fields": "id,published",
            "limit": 100,
            "access_token": token,
        },
        secrets,
    )
    if vid_err:
        record["field_errors"]["videos"] = vid_err
    elif videos is not None:
        published_ids = {
            str(v.get("id"))
            for v in videos
            if v.get("id") and v.get("published") is True
        }
        record["videos_uploaded"] = len(published_ids)

    # 3. Scheduled posts count + earliest upcoming publish time via /{page_id}/scheduled_posts
    scheduled_rows, sched_err = fetch_paginated(
        session,
        f"{base}/{page_id}/scheduled_posts",
        {
            "fields": "id,scheduled_publish_time",
            "limit": 100,
            "access_token": token,
        },
        secrets,
    )
    if sched_err:
        record["field_errors"]["scheduled_posts"] = sched_err
    elif scheduled_rows is not None:
        sched_ids: set[str] = set()
        future_timestamps: list[int] = []
        for row in scheduled_rows:
            row_id = str(row.get("id") or "").strip()
            if row_id:
                sched_ids.add(row_id)
            ts = parse_meta_timestamp(row.get("scheduled_publish_time"))
            if ts is not None and ts >= now_ts:
                future_timestamps.append(ts)
        record["videos_scheduled"] = len(sched_ids)
        if future_timestamps:
            record["next_post_at"] = unix_to_iso_utc(min(future_timestamps))

    if not record["field_errors"]:
        record["status"] = "ok"
    elif "profile" in record["field_errors"] and len(record["field_errors"]) >= 3:
        record["status"] = "error"
        record["error"] = record["field_errors"]["profile"]
    else:
        record["status"] = "partial"
        record["error"] = "; ".join(f"{k}: {v}" for k, v in record["field_errors"].items())

    return record


def sum_optional(values: list[int | None]) -> int | None:
    present = [v for v in values if v is not None]
    return sum(present) if present else None


def build_stats_payload(
    cfg: dict[str, Any],
    page_records: list[dict[str, Any]],
    graph_version: str,
    now_ts: int,
    repo: str = DEFAULT_REPO,
) -> dict[str, Any]:
    """Assemble the complete state/page_stats.json payload with null-safe totals."""
    connected = sum(1 for p in page_records if p.get("status") in {"ok", "partial"})
    next_candidates: list[tuple[int, dict[str, Any]]] = []
    for p in page_records:
        ts = parse_meta_timestamp(p.get("next_post_at"))
        if ts is not None and ts >= now_ts:
            next_candidates.append((ts, p))
    next_candidates.sort(key=lambda pair: pair[0])

    next_post_at = unix_to_iso_utc(next_candidates[0][0]) if next_candidates else None
    next_post_page = (
        {"slot": next_candidates[0][1]["slot"], "name": next_candidates[0][1]["name"]}
        if next_candidates
        else None
    )

    return {
        "schema_version": 1,
        "generated_at": unix_to_iso_utc(now_ts),
        "graph_api_version": graph_version,
        "timezone": str(cfg.get("timezone") or DEFAULT_TIMEZONE),
        "repo": repo,
        "source": "meta_graph_api",
        "totals": {
            "configured_pages": len(page_records),
            "connected_pages": connected,
            "followers_count": sum_optional([p.get("followers_count") for p in page_records]),
            "likes_count": sum_optional([p.get("likes_count") for p in page_records]),
            "videos_uploaded": sum_optional([p.get("videos_uploaded") for p in page_records]),
            "videos_scheduled": sum_optional([p.get("videos_scheduled") for p in page_records]),
            "next_post_at": next_post_at,
            "next_post_page": next_post_page,
        },
        "pages": page_records,
    }


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".page_stats_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Collect read-only Facebook Page stats into state/page_stats.json.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--allow-unconfigured", action="store_true", help="Exit 0 without overwriting output if no tokens are set.")
    args = parser.parse_args(argv)

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    pages = cfg.get("pages", [])
    graph_version = os.environ.get("GRAPH_API_VERSION", cfg.get("graph_api_version", DEFAULT_GRAPH_VERSION)).strip() or DEFAULT_GRAPH_VERSION
    base = f"https://graph.facebook.com/{graph_version}"

    all_secrets = [os.environ.get(str(p.get("token_env") or ""), "").strip() for p in pages]
    all_secrets.append(os.environ.get("META_APP_SECRET", "").strip())

    has_any_token = any(
        os.environ.get(str(p.get("token_env") or ""), "").strip()
        for p in pages
    )
    if not has_any_token and args.allow_unconfigured:
        print("No Facebook Page tokens found in environment; skipping stats collection.")
        return 0

    import requests

    session = requests.Session()
    now_ts = int(datetime.now(timezone.utc).timestamp())
    records: list[dict[str, Any]] = []
    errors = 0

    for page_cfg in pages:
        rec = collect_page_stats(session, base, page_cfg, all_secrets, now_ts)
        records.append(rec)
        if rec["status"] in {"error", "partial"}:
            errors += 1
        print(
            f"[{rec['status'].upper()}] {rec['slot']}: {rec['name']} | "
            f"followers={rec['followers_count']} likes={rec['likes_count']} "
            f"uploaded={rec['videos_uploaded']} scheduled={rec['videos_scheduled']} "
            f"next={rec['next_post_at'] or '—'}"
        )
        if rec["error"]:
            print(f"  note: {rec['error']}")

    repo = os.environ.get("GITHUB_REPOSITORY", "").strip() or DEFAULT_REPO
    payload = build_stats_payload(cfg, records, graph_version, now_ts, repo=repo)
    write_json_atomic(args.output, payload)
    print(
        f"Wrote {args.output}: connected={payload['totals']['connected_pages']}/{payload['totals']['configured_pages']}, "
        f"followers={payload['totals']['followers_count']}, likes={payload['totals']['likes_count']}, "
        f"uploaded={payload['totals']['videos_uploaded']}, scheduled={payload['totals']['videos_scheduled']}"
    )
    # Fail workflow only if ALL pages failed completely
    if records and all(r["status"] in {"error", "missing_credentials"} for r in records):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
