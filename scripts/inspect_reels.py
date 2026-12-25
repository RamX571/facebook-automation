#!/usr/bin/env python3
"""Read-only inspector for public Page URLs, Reel permalinks, privacy, and BlinkShift captions."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "pages.json"


def redact(text: str, secrets: list[str]) -> str:
    cleaned = text or ""
    for s in secrets:
        if s and len(s) >= 8:
            cleaned = cleaned.replace(s, "[REDACTED]")
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    return cleaned


def api_get(session: requests.Session, url: str, params: dict[str, Any], secrets: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    try:
        r = session.get(url, params=params, timeout=30)
        data = r.json()
        if r.status_code >= 400 or "error" in data:
            return None, redact(str(data.get("error", {}).get("message") or r.text), secrets)
        return data, None
    except Exception as exc:
        return None, redact(str(exc), secrets)


def main() -> int:
    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    version = os.environ.get("GRAPH_API_VERSION") or cfg.get("graph_api_version") or "v27.0"
    base = f"https://graph.facebook.com/{version}"
    pages = cfg.get("pages", [])
    secrets = [os.environ.get(p["token_env"], "").strip() for p in pages]
    session = requests.Session()

    target_action = os.environ.get("INSPECT_ACTION", "inspect").strip().lower()

    if target_action == "clean_markdown_titles":
        state_path = REPO_ROOT / "state" / "scheduled_log.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        token_by_slot = {p["slot"]: os.environ.get(p["token_env"], "").strip() for p in pages}
        fixed = 0
        failed = 0
        for entry in state.get("scheduled", []):
            slot = entry.get("page_slot")
            vid_id = entry.get("fb_video_id")
            title = (entry.get("title") or "").strip()
            token = token_by_slot.get(slot, "")
            if not vid_id or not token or not title:
                continue
            # Check current live title first so we only update videos that still have ** or __
            live, lerr = api_get(session, f"{base}/{vid_id}", {"fields": "id,title", "access_token": token}, secrets)
            if lerr or not live:
                continue
            live_title = live.get("title") or ""
            if "**" not in live_title and "__" not in live_title:
                continue
            resp = session.post(f"{base}/{vid_id}", data={"title": title, "access_token": token}, timeout=30)
            body = resp.json() if resp.content else {}
            if resp.status_code >= 400 or "error" in body:
                print(f"[ERR] {slot} {vid_id}: {redact(json.dumps(body), secrets)}")
                failed += 1
            else:
                print(f"[OK] {slot} {vid_id}: cleaned title -> {title[:70]}")
                fixed += 1
        print(f"Summary: fixed={fixed}, failed={failed}")
        return 1 if failed > 0 else 0

    if target_action == "update_blinkshift":
        page = next(p for p in pages if p["slot"] == "page1")
        token = os.environ.get(page["token_env"], "").strip()
        updates_json = os.environ.get("BLINKSHIFT_UPDATES_JSON", "{}")
        updates = json.loads(updates_json)
        for vid_id, payload in updates.items():
            data = {"access_token": token}
            if payload.get("title"):
                data["title"] = payload["title"]
            if payload.get("description"):
                data["description"] = payload["description"]
            resp = session.post(f"{base}/{vid_id}", data=data, timeout=30)
            body = resp.json()
            if resp.status_code >= 400 or "error" in body:
                print(f"[ERR] {vid_id}: {redact(json.dumps(body), secrets)}")
            else:
                print(f"[OK] Updated {vid_id}: {body}")
        return 0

    for p in pages:
        slot = p["slot"]
        pid = os.environ.get(p["page_id_env"], "").strip() or p.get("page_id", "")
        token = os.environ.get(p["token_env"], "").strip()
        if not pid or not token:
            continue

        print(f"=== {slot} ===")
        prof, perr = api_get(
            session,
            f"{base}/{pid}",
            {"fields": "id,name,username,link,is_published,verification_status", "access_token": token},
            secrets,
        )
        if perr:
            print(f"  profile ERR: {perr}")
        else:
            print(f"  is_published={prof.get('is_published')} link={prof.get('link')} username={prof.get('username')}")

        vids, verr = api_get(
            session,
            f"{base}/{pid}/videos",
            {
                "fields": "id,title,description,permalink_url,privacy,published,status,created_time,length,views",
                "limit": 10,
                "access_token": token,
            },
            secrets,
        )
        if verr:
            print(f"  videos ERR: {verr}")
            continue
        for v in (vids or {}).get("data", []):
            priv = (v.get("privacy") or {}).get("value")
            st = (v.get("status") or {}).get("video_status")
            cap = (v.get("title") or v.get("description") or "").replace("\n", " ")[:70]
            print(
                f"  vid={v.get('id')} pub={v.get('published')} priv={priv} status={st} "
                f"views={v.get('views', 0)} len={v.get('length')} url=https://www.facebook.com{v.get('permalink_url') or ''} | {cap}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
