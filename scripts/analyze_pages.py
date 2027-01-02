#!/usr/bin/env python3
"""Read-only Meta Graph API v27.0 analytics collector for all configured Facebook Pages.

Never modifies Facebook content, never prints raw access tokens or secrets.
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "pages.json"
IST = ZoneInfo("Asia/Kolkata")


def redact(text: str, secrets: list[str]) -> str:
    cleaned = text or ""
    for s in secrets:
        if s and len(s) >= 8:
            cleaned = cleaned.replace(s, "[REDACTED]")
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    cleaned = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", cleaned)
    return cleaned


def api_get(
    session: requests.Session,
    url: str,
    params: dict[str, Any],
    secrets: list[str],
    timeout: int = 30,
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        resp = session.get(url, params=params, timeout=timeout)
        data = resp.json()
        if resp.status_code >= 400 or "error" in data:
            err = data.get("error", {}) if isinstance(data, dict) else {}
            code = err.get("code")
            msg = redact(str(err.get("message") or resp.text), secrets)
            return None, f"HTTP {resp.status_code} (code={code}): {msg}"
        return data, None
    except Exception as exc:
        return None, redact(str(exc), secrets)


def fmt_ist(iso_str: str | None) -> str:
    if not iso_str:
        return "-"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone(IST).strftime("%Y-%m-%d %H:%M IST")
    except Exception:
        return iso_str


def safe_summary_count(obj: Any) -> int:
    if isinstance(obj, dict):
        summary = obj.get("summary")
        if isinstance(summary, dict):
            return int(summary.get("total_count") or 0)
    return 0


def short_text(text: str | None, limit: int = 72) -> str:
    if not text:
        return "(no caption)"
    line = " ".join(text.strip().splitlines()).replace("**", "")
    line = re.sub(r"\s+", " ", line).strip()
    return (line[: limit - 1] + "…") if len(line) > limit else line


def resolve_user_page_tokens(
    session: requests.Session,
    base: str,
    user_token: str,
    secrets: list[str],
) -> dict[str, str]:
    tok = (user_token or "").strip()
    if not tok:
        return {}
    by_id: dict[str, str] = {}
    next_url: str | None = f"{base}/me/accounts"
    next_params: dict[str, Any] | None = {
        "fields": "id,name,access_token",
        "limit": 100,
        "access_token": tok,
    }
    for _ in range(10):
        if not next_url:
            break
        data, err = api_get(session, next_url, next_params or {}, secrets)
        if err or not data:
            print(f"[warn] /me/accounts token lookup failed: {err}")
            break
        for row in data.get("data") or []:
            if isinstance(row, dict):
                pid = str(row.get("id") or "").strip()
                ptok = str(row.get("access_token") or "").strip()
                if pid and ptok:
                    by_id[pid] = ptok
        nxt = (data.get("paging") or {}).get("next")
        next_url = str(nxt) if nxt else None
        next_params = None
    return by_id


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    version = os.environ.get("GRAPH_API_VERSION") or cfg.get("graph_api_version") or "v27.0"
    base = f"https://graph.facebook.com/{version}"

    pages = cfg.get("pages", [])
    user_token = os.environ.get("FB_USER_TOKEN", "").strip()
    all_secrets = [os.environ.get(p["token_env"], "").strip() for p in pages]
    all_secrets.extend([user_token, os.environ.get("META_APP_SECRET", "").strip()])

    session = requests.Session()
    me_tokens: dict[str, str] = {}
    if user_token and any(p.get("enabled", True) and not os.environ.get(p["token_env"], "").strip() for p in pages):
        me_tokens = resolve_user_page_tokens(session, base, user_token, all_secrets)
        all_secrets.extend(me_tokens.values())

    now_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M IST")
    print(f"# Live Facebook Page Analysis Report ({now_ist})")
    print(f"Graph API: `{version}` | Mode: read-only\n")

    report: dict[str, Any] = {"generated_at": now_ist, "graph_api": version, "pages": []}

    for p in pages:
        slot = p["slot"]
        name_fallback = p.get("name", slot)
        if not p.get("enabled", True):
            print(f"## {slot}: {name_fallback} — SKIPPED (disabled in config)")
            continue
        page_id = os.environ.get(p["page_id_env"], "").strip() or p.get("page_id", "")
        token = os.environ.get(p["token_env"], "").strip() or me_tokens.get(page_id, "")

        if not page_id or not token:
            print(f"## {slot}: {name_fallback} — SKIPPED (missing env credentials)")
            continue

        if not os.environ.get(p["token_env"], "").strip() and token:
            print(f"[auth] Resolved live Page token in-memory for {slot} ({name_fallback}) via /me/accounts.")

        print(f"## {slot}: {name_fallback} (`{page_id}`)")

        # 1. Page profile
        profile, prof_err = api_get(
            session,
            f"{base}/{page_id}",
            {
                "fields": "id,name,fan_count,followers_count,talking_about_count,category,verification_status,link",
                "access_token": token,
            },
            all_secrets,
        )
        if prof_err:
            print(f"- Profile ERROR: {prof_err}")
            profile = {}
        else:
            print(
                f"- **Name:** `{profile.get('name', name_fallback).strip()}` | "
                f"**Category:** {profile.get('category', '-')} | "
                f"**Followers:** {profile.get('followers_count', 0)} | "
                f"**Likes:** {profile.get('fan_count', 0)} | "
                f"**Talking About:** {profile.get('talking_about_count', 0)}"
            )

        # 2. Check scheduled posts
        sched, sched_err = api_get(
            session,
            f"{base}/{page_id}/scheduled_posts",
            {"fields": "id,scheduled_publish_time", "limit": 100, "access_token": token},
            all_secrets,
        )
        sched_count = len((sched or {}).get("data", [])) if not sched_err else -1

        # 3. Check videos / Reels (published + drafts)
        videos_data, vid_err = api_get(
            session,
            f"{base}/{page_id}/videos",
            {
                "fields": (
                    "id,title,description,created_time,length,published,views,permalink_url,privacy,status,"
                    "likes.summary(true).limit(0),comments.summary(true).limit(0)"
                ),
                "limit": 50,
                "access_token": token,
            },
            all_secrets,
        )
        videos = (videos_data or {}).get("data", []) if not vid_err else []
        published_vids = [v for v in videos if v.get("published", True)]
        unpublished_vids = [v for v in videos if not v.get("published", True)]

        # 4. Also check published_posts for shares & reactions
        posts_data, posts_err = api_get(
            session,
            f"{base}/{page_id}/published_posts",
            {
                "fields": (
                    "id,message,created_time,shares,"
                    "reactions.summary(true).limit(0),comments.summary(true).limit(0)"
                ),
                "limit": 50,
                "access_token": token,
            },
            all_secrets,
        )
        posts = (posts_data or {}).get("data", []) if not posts_err else []

        # 5. Probe page_insights (read_insights scope check)
        insights_data, ins_err = api_get(
            session,
            f"{base}/{page_id}/insights",
            {
                "metric": "page_post_engagements,page_views_total",
                "period": "days_28",
                "access_token": token,
            },
            all_secrets,
        )
        insights_summary: dict[str, Any] = {}
        if ins_err:
            insights_status = f"unavailable ({ins_err})"
        else:
            insights_status = "available"
            for m in (insights_data or {}).get("data", []):
                vals = m.get("values") or []
                latest_val = vals[-1].get("value") if vals else None
                insights_summary[m.get("name", "?")] = latest_val

        # Totals from videos
        total_views = sum(int(v.get("views") or 0) for v in published_vids)
        total_likes = sum(safe_summary_count(v.get("likes")) for v in published_vids)
        total_comments = sum(safe_summary_count(v.get("comments")) for v in published_vids)

        # Totals from published_posts
        post_reactions = sum(safe_summary_count(pt.get("reactions")) for pt in posts)
        post_comments = sum(safe_summary_count(pt.get("comments")) for pt in posts)
        post_shares = sum(int((pt.get("shares") or {}).get("count") or 0) for pt in posts)

        print(f"- **Scheduled Posts (API):** {sched_count if sched_count >= 0 else f'ERR: {sched_err}'}")
        if vid_err:
            print(f"- **Videos API:** ERROR: {vid_err}")
        else:
            print(
                f"- **Videos/Reels:** {len(published_vids)} published, {len(unpublished_vids)} unpublished/scheduled | "
                f"**Views:** {total_views} | **Likes:** {total_likes} | **Comments:** {total_comments}"
            )
        if posts_err:
            print(f"- **Published Posts API:** ERROR: {posts_err}")
        else:
            print(
                f"- **Published Feed Posts ({len(posts)}):** "
                f"**Reactions:** {post_reactions} | **Comments:** {post_comments} | **Shares:** {post_shares}"
            )
        print(f"- **Insights API (`read_insights`):** {insights_status}")
        if insights_summary:
            print(f"  - 28d Insights: {json.dumps(insights_summary)}")

        # Print per-video breakdown for published videos (sorted newest first)
        pub_sorted = sorted(published_vids, key=lambda x: x.get("created_time") or "", reverse=True)
        if pub_sorted:
            print(f"- **Recent Published Videos/Reels (top 15):**")
            for v in pub_sorted[:15]:
                vid_id = v.get("id")
                views = int(v.get("views") or 0)
                likes = safe_summary_count(v.get("likes"))
                comments = safe_summary_count(v.get("comments"))
                length = float(v.get("length") or 0)
                priv = (v.get("privacy") or {}).get("value") or "-"
                st = (v.get("status") or {}).get("video_status") or "-"
                perm = v.get("permalink_url") or ""
                url = f"https://www.facebook.com{perm}" if perm.startswith("/") else perm
                label = v.get("title") or v.get("description") or ""
                print(
                    f"  - `{vid_id}` | {fmt_ist(v.get('created_time'))} | "
                    f"{length:.0f}s | views={views} likes={likes} comments={comments} "
                    f"priv={priv} status={st} | {url} | {short_text(label)}"
                )
                vi_data, vi_err = api_get(
                    session,
                    f"{base}/{vid_id}/video_insights",
                    {
                        "metric": "total_video_views,blue_reels_play_count,fb_reels_total_plays,fb_reels_replay_count",
                        "access_token": token,
                    },
                    all_secrets,
                )
                if vi_err:
                    print(f"    - video_insights: unavailable ({vi_err})")
                else:
                    vi_map = {}
                    for m in (vi_data or {}).get("data", []):
                        vals = m.get("values") or []
                        vi_map[m.get("name", "?")] = vals[-1].get("value") if vals else None
                    if vi_map:
                        print(f"    - video_insights: {json.dumps(vi_map)}")

        # Print top published posts if any have engagement
        if posts:
            posts_sorted = sorted(
                posts,
                key=lambda pt: (
                    safe_summary_count(pt.get("reactions"))
                    + safe_summary_count(pt.get("comments")) * 2
                    + int((pt.get("shares") or {}).get("count") or 0) * 3
                ),
                reverse=True,
            )
            engaged_posts = [
                pt for pt in posts_sorted
                if (
                    safe_summary_count(pt.get("reactions"))
                    + safe_summary_count(pt.get("comments"))
                    + int((pt.get("shares") or {}).get("count") or 0)
                ) > 0
            ]
            if engaged_posts:
                print(f"- **Top Engaged Feed Posts (top 5):**")
                for pt in engaged_posts[:5]:
                    r = safe_summary_count(pt.get("reactions"))
                    c = safe_summary_count(pt.get("comments"))
                    sh = int((pt.get("shares") or {}).get("count") or 0)
                    print(
                        f"  - `{pt.get('id')}` | {fmt_ist(pt.get('created_time'))} | "
                        f"reactions={r} comments={c} shares={sh} | {short_text(pt.get('message'))}"
                    )

        print()
        report["pages"].append(
            {
                "slot": slot,
                "name": (profile or {}).get("name", name_fallback).strip(),
                "page_id": page_id,
                "enabled": p.get("enabled", False),
                "category": (profile or {}).get("category"),
                "followers_count": (profile or {}).get("followers_count", 0),
                "fan_count": (profile or {}).get("fan_count", 0),
                "talking_about_count": (profile or {}).get("talking_about_count", 0),
                "scheduled_count": sched_count,
                "published_videos_count": len(published_vids),
                "unpublished_videos_count": len(unpublished_vids),
                "total_video_views": total_views,
                "total_video_likes": total_likes,
                "total_video_comments": total_comments,
                "published_posts_count": len(posts),
                "post_reactions": post_reactions,
                "post_comments": post_comments,
                "post_shares": post_shares,
                "insights_available": ins_err is None,
                "insights_28d": insights_summary,
            }
        )

    print("```json")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print("```")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
