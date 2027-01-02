#!/usr/bin/env python3
"""Automated Google Drive -> Meta Graph API v27.0 Facebook Page video & Reel scheduler.

Features:
- Reads videos, thumbnails, and metadata (per-video JSON sidecar, schedule.csv,
  or Google Sheet named 'schedule'/'metadata') from a Google Drive Export folder.
- Schedules natively on up to 3 (or more) Facebook Pages via Meta's official
  Graph API v27.0 (/videos and 3-step /video_reels flows).
- Validates Meta scheduling windows (10 min - 29 days for Reels, 10 min - 180 days for videos).
- Prevents duplicate scheduling using state/scheduled_log.json keyed by (drive_file_id, page_slot)
  and moves fully scheduled files to an optional Done folder in Google Drive.
- Supports --dry-run (validate without uploading) and --check-tokens (read-only token health check).
- Never logs raw access tokens, App Secrets, or Service Account private keys.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_cleanup  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "pages.json"
EXAMPLE_CONFIG_PATH = REPO_ROOT / "config" / "pages.example.json"
DEFAULT_STATE_PATH = REPO_ROOT / "state" / "scheduled_log.json"
DEFAULT_TIMEZONE = "Asia/Kolkata"
DEFAULT_GRAPH_VERSION = "v27.0"

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".m4v"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
CSV_META_NAMES = {"schedule.csv", "metadata.csv"}
SHEET_META_NAMES = {"schedule", "metadata"}
GOOGLE_SHEET_MIME = "application/vnd.google-apps.spreadsheet"
GOOGLE_DOC_MIME = "application/vnd.google-apps.document"
GOOGLE_FOLDER_MIME = "application/vnd.google-apps.folder"

MIN_SCHEDULE_LEAD_SECONDS = 10 * 60       # Meta minimum: 10 minutes
RECOMMENDED_LEAD_SECONDS = 12 * 60        # Buffer for upload processing
MAX_REEL_LEAD_SECONDS = 29 * 24 * 3600    # Meta Reels API max: 29 days
MAX_VIDEO_LEAD_SECONDS = 180 * 24 * 3600  # Meta Page Videos max: ~6 months (safe 180 days)
MAX_THUMBNAIL_BYTES = 10 * 1024 * 1024    # Meta max thumbnail size: 10 MB
MULTIPART_UPLOAD_LIMIT = 20 * 1024 * 1024 # Use resumable chunks above 20 MB
CHUNK_SIZE_BYTES = 4 * 1024 * 1024        # 4 MB chunks for resumable video upload
SLOT_CONFLICT_SECONDS = 10 * 60           # Treat scheduled slots within 10 min as occupied
DEFAULT_SCHEDULE_DAYS_AHEAD = 7
DEFAULT_MAX_UPLOADS_PER_PAGE = 4


class MetaAPIError(RuntimeError):
    """Structured error raised for Meta Graph API failures."""

    def __init__(self, message: str, code: int | None = None, subcode: int | None = None, category: str = "api_error"):
        super().__init__(message)
        self.code = code
        self.subcode = subcode
        self.category = category


@dataclass(frozen=True)
class PageConfig:
    slot: str
    page_id_env: str
    token_env: str
    page_id: str = ""
    token: str = ""
    name: str = ""
    default_type: str = "auto"
    enabled: bool = True
    export_folder_id: str = ""
    schedule_times: list[str] = field(default_factory=list)
    move_to_done: bool = False
    start_from_video: int = 1


@dataclass
class VideoJob:
    drive_file_id: str
    file_name: str
    mime_type: str
    page_slots: list[str]
    video_type: str
    title: str
    description: str
    scheduled_time_raw: Any
    thumbnail_file: str | None
    sidecar_file_id: str | None
    thumbnail_file_id: str | None
    per_page_overrides: dict[str, dict[str, Any]]
    metadata_source: str
    pinned_comment: str = ""
    subfolder_name: str = ""


def redact_secrets(text: str, secrets_to_hide: list[str] | None = None) -> str:
    """Mask tokens and secret strings before writing to stdout/stderr."""
    if not text:
        return text
    cleaned = text
    for secret in secrets_to_hide or []:
        if secret and len(secret) >= 8:
            cleaned = cleaned.replace(secret, f"{secret[:3]}...{secret[-3:]}")
    # Also mask common Meta token prefixes defensively
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    cleaned = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", cleaned)
    return cleaned


def mask_token(token: str) -> str:
    if not token:
        return "(missing)"
    if len(token) <= 10:
        return "[REDACTED]"
    return f"{token[:4]}...{token[-4:]}"


def classify_meta_error(code: int | None) -> str:
    if code == 190:
        return "token_invalid"
    if code in {10, 200, 283}:
        return "permission_error"
    if code == 368:
        return "policy_block"
    if code in {4, 17, 32, 613, 80001, 80006}:
        return "rate_limit"
    if code == 100:
        return "invalid_parameter"
    return "api_error"


def parse_scheduled_time(raw: Any, default_tz: str = DEFAULT_TIMEZONE) -> int:
    """Convert Unix timestamp, ISO-8601 string, or naive datetime string to Unix seconds."""
    if raw is None or str(raw).strip() == "":
        raise ValueError("scheduled_time is empty")

    if isinstance(raw, (int, float)):
        return int(raw)

    value = str(raw).strip()
    if value.isdigit():
        return int(value)

    tz = ZoneInfo(default_tz)
    normalized = value.replace("Z", "+00:00")
    dt: datetime | None = None

    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M"):
            try:
                dt = datetime.strptime(value, fmt)
                break
            except ValueError:
                continue

    if dt is None:
        raise ValueError(
            f"Unsupported scheduled_time format '{value}'. "
            "Use ISO-8601 like '2026-12-25T18:30:00+05:30' or '2026-12-25 18:30'."
        )

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)

    return int(dt.astimezone(timezone.utc).timestamp())


def validate_schedule_window(unix_ts: int, video_type: str, now_ts: int | None = None) -> tuple[str, str | None]:
    """Validate scheduled timestamp against Meta's official lead-time windows.

    Returns ("ok" | "too_soon" | "too_far", message_or_none).
    """
    current = int(time.time()) if now_ts is None else int(now_ts)
    delta = unix_ts - current

    if delta < MIN_SCHEDULE_LEAD_SECONDS:
        return (
            "too_soon",
            f"scheduled_time is only {delta}s from now (Meta requires at least 10 minutes / 600s).",
        )

    max_allowed = MAX_REEL_LEAD_SECONDS if video_type == "reel" else MAX_VIDEO_LEAD_SECONDS
    max_label = "29 days" if video_type == "reel" else "180 days (~6 months)"
    if delta > max_allowed:
        return (
            "too_far",
            f"scheduled_time is {delta / 86400:.1f} days out (exceeds {video_type} limit of {max_label}). "
            "Will be picked up automatically on a future run.",
        )

    if delta < RECOMMENDED_LEAD_SECONDS:
        return (
            "ok",
            f"Note: scheduled_time is {delta // 60} min out (tight margin for large uploads).",
        )

    return ("ok", None)


def format_ist(unix_ts: int, tz_name: str = DEFAULT_TIMEZONE) -> str:
    return datetime.fromtimestamp(unix_ts, tz=ZoneInfo(tz_name)).isoformat()


def load_config(config_path: Path | None = None) -> tuple[dict[str, Any], list[PageConfig]]:
    path = config_path or (DEFAULT_CONFIG_PATH if DEFAULT_CONFIG_PATH.exists() else EXAMPLE_CONFIG_PATH)
    data = json.loads(path.read_text(encoding="utf-8"))

    pages: list[PageConfig] = []
    for item in data.get("pages", []):
        page_id_env = item["page_id_env"]
        token_env = item["token_env"]
        name_env = item.get("name_env", "")
        raw_times = item.get("schedule_times") or []
        schedule_times = [str(t).strip() for t in raw_times if str(t).strip()]
        pages.append(
            PageConfig(
                slot=item["slot"],
                page_id_env=page_id_env,
                token_env=token_env,
                page_id=os.environ.get(page_id_env, "").strip() or str(item.get("page_id") or "").strip(),
                token=os.environ.get(token_env, "").strip(),
                name=(os.environ.get(name_env, "").strip() if name_env else "") or item.get("name", ""),
                default_type=item.get("default_type", data.get("default_type", "auto")).lower(),
                enabled=bool(item.get("enabled", True)),
                export_folder_id=str(item.get("export_folder_id") or "").strip(),
                schedule_times=schedule_times,
                move_to_done=bool(item.get("move_to_done", False)),
                start_from_video=max(1, int(item.get("start_from_video", 1))),
            )
        )
    return data, pages


def resolve_missing_page_tokens_from_user_token(
    pages: list[PageConfig],
    graph_version: str,
    user_token: str,
    app_secret: str = "",
    session: Any | None = None,
) -> list[PageConfig]:
    """Fill missing tokens for enabled Pages in-memory via GET /me/accounts using FB_USER_TOKEN."""
    tok = (user_token or "").strip()
    if not tok or not any(p.enabled and p.page_id and not p.token for p in pages):
        return pages
    if session is None:
        import requests
        session = requests.Session()
    hide = [tok, app_secret]
    by_id: dict[str, str] = {}
    next_url: str | None = f"https://graph.facebook.com/{graph_version}/me/accounts"
    next_params: dict[str, Any] | None = {
        "fields": "id,name,access_token",
        "limit": 100,
        "access_token": tok,
    }
    for _ in range(10):
        if not next_url:
            break
        try:
            resp = session.get(next_url, params=next_params or {}, timeout=30)
            body = resp.json() if resp.content else {}
            if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
                err = body.get("error", {}) if isinstance(body, dict) else {}
                msg = redact_secrets(str(err.get("message") or resp.text), hide)
                print(f"[warn] Could not resolve missing Page tokens via /me/accounts: HTTP {resp.status_code} (code={err.get('code')}): {msg}")
                return pages
            for row in (body.get("data") or []):
                if isinstance(row, dict):
                    pid = str(row.get("id") or "").strip()
                    ptok = str(row.get("access_token") or "").strip()
                    if pid and ptok:
                        by_id[pid] = ptok
            nxt = ((body.get("paging") or {}).get("next")) if isinstance(body, dict) else None
            next_url = str(nxt) if nxt else None
            next_params = None
        except Exception as exc:
            print(f"[warn] Could not resolve missing Page tokens via /me/accounts: {redact_secrets(str(exc), hide)}")
            return pages

    updated: list[PageConfig] = []
    for p in pages:
        if p.enabled and p.page_id and not p.token and p.page_id in by_id:
            print(f"[auth] Resolved live Page token in-memory for {p.slot} ({p.name}) via /me/accounts.")
            updated.append(
                PageConfig(
                    slot=p.slot,
                    page_id_env=p.page_id_env,
                    token_env=p.token_env,
                    page_id=p.page_id,
                    token=by_id[p.page_id],
                    name=p.name,
                    default_type=p.default_type,
                    enabled=p.enabled,
                    export_folder_id=p.export_folder_id,
                    schedule_times=list(p.schedule_times),
                    move_to_done=p.move_to_done,
                    start_from_video=p.start_from_video,
                )
            )
        else:
            updated.append(p)
    return updated


def resolve_target_pages(raw_target: Any, configured_pages: list[PageConfig]) -> list[str]:
    """Resolve metadata 'page'/'pages' selector to configured page slot names."""
    if raw_target is None:
        raise ValueError("Missing 'page' or 'pages' field in metadata.")

    if isinstance(raw_target, str):
        tokens = [part.strip() for part in raw_target.split(",") if part.strip()]
    elif isinstance(raw_target, list):
        tokens = [str(part).strip() for part in raw_target if str(part).strip()]
    else:
        raise ValueError(f"Unsupported page selector type: {type(raw_target).__name__}")

    if not tokens:
        raise ValueError("Empty 'page'/'pages' selector in metadata.")

    by_slot = {p.slot.lower(): p.slot for p in configured_pages}
    by_id = {p.page_id: p.slot for p in configured_pages if p.page_id}
    by_name = {p.name.lower(): p.slot for p in configured_pages if p.name}

    resolved: list[str] = []
    for token in tokens:
        lower = token.lower()
        if lower == "all":
            active = [p.slot for p in configured_pages if p.page_id and p.token]
            target_list = active if active else [p.slot for p in configured_pages]
            for slot in target_list:
                if slot not in resolved:
                    resolved.append(slot)
        elif lower in by_slot:
            slot = by_slot[lower]
            if slot not in resolved:
                resolved.append(slot)
        elif token in by_id:
            slot = by_id[token]
            if slot not in resolved:
                resolved.append(slot)
        elif lower in by_name:
            slot = by_name[lower]
            if slot not in resolved:
                resolved.append(slot)
        else:
            known = ", ".join(p.slot for p in configured_pages)
            raise ValueError(f"Unknown page selector '{token}'. Valid slots: {known} (or 'all', Page ID, or Page name).")

    return resolved


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {"version": 1, "scheduled": []}
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if "scheduled" not in data or not isinstance(data["scheduled"], list):
        data["scheduled"] = []
    return data


def save_state(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".scheduled_log_", suffix=".json", dir=str(state_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, state_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def scheduled_keys(state: dict[str, Any]) -> set[str]:
    return {
        f"{entry['drive_file_id']}:{entry['page_slot']}"
        for entry in state.get("scheduled", [])
        if entry.get("drive_file_id") and entry.get("page_slot")
    }


def is_video_file(file_meta: dict[str, Any]) -> bool:
    mime = (file_meta.get("mimeType") or "").lower()
    name = (file_meta.get("name") or "").lower()
    return mime.startswith("video/") or Path(name).suffix in VIDEO_EXTENSIONS


def is_image_file(file_meta: dict[str, Any]) -> bool:
    mime = (file_meta.get("mimeType") or "").lower()
    name = (file_meta.get("name") or "").lower()
    return mime.startswith("image/") or Path(name).suffix in IMAGE_EXTENSIONS


def parse_csv_metadata(csv_text: str) -> dict[str, dict[str, Any]]:
    """Parse schedule.csv content into a dict keyed by lowercase video filename."""
    rows: dict[str, dict[str, Any]] = {}
    reader = csv.DictReader(io.StringIO(csv_text))
    for raw_row in reader:
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items()}
        video_name = row.get("video_file") or row.get("filename") or row.get("file") or ""
        if not video_name:
            continue
        rows[video_name.lower()] = {
            "page": row.get("page") or row.get("pages") or "",
            "type": row.get("type") or row.get("video_type") or "auto",
            "title": row.get("title") or "",
            "description": row.get("description") or row.get("caption") or "",
            "scheduled_time": row.get("scheduled_time") or row.get("schedule_time") or "",
            "thumbnail_file": row.get("thumbnail_file") or row.get("thumbnail") or "",
        }
    return rows


def build_jobs_from_drive_listing(
    files: list[dict[str, Any]],
    sidecar_json_by_id: dict[str, dict[str, Any]],
    csv_rows: dict[str, dict[str, Any]],
    configured_pages: list[PageConfig],
) -> tuple[list[VideoJob], list[str]]:
    """Match Drive videos with sidecar JSON / CSV metadata and thumbnail images."""
    warnings: list[str] = []
    json_by_stem: dict[str, dict[str, Any]] = {}
    images_by_name: dict[str, dict[str, Any]] = {}
    images_by_stem: dict[str, dict[str, Any]] = {}
    videos: list[dict[str, Any]] = []

    for f in files:
        name = f.get("name") or ""
        lower_name = name.lower()
        stem = Path(name).stem.lower()
        if is_video_file(f):
            videos.append(f)
        elif lower_name.endswith(".json") and lower_name not in {"scheduled_log.json", "pages.json"}:
            json_by_stem[stem] = f
        elif is_image_file(f):
            images_by_name[lower_name] = f
            images_by_stem.setdefault(stem, f)

    jobs: list[VideoJob] = []
    for video in sorted(videos, key=lambda x: (x.get("name") or "").lower()):
        v_id = video["id"]
        v_name = video["name"]
        v_stem = Path(v_name).stem.lower()

        meta: dict[str, Any] | None = None
        sidecar_id: str | None = None
        source_label = ""

        if v_stem in json_by_stem:
            sidecar_file = json_by_stem[v_stem]
            sidecar_id = sidecar_file["id"]
            meta = sidecar_json_by_id.get(sidecar_id)
            source_label = f"sidecar:{sidecar_file['name']}"
        elif v_name.lower() in csv_rows:
            meta = csv_rows[v_name.lower()]
            source_label = "csv"

        if meta is None:
            warnings.append(f"Skipping '{v_name}': no matching sidecar JSON ({Path(v_name).stem}.json) or CSV row found.")
            continue

        raw_page = meta.get("page") if meta.get("page") not in (None, "") else meta.get("pages")
        try:
            page_slots = resolve_target_pages(raw_page, configured_pages)
        except ValueError as exc:
            warnings.append(f"Skipping '{v_name}' ({source_label}): {exc}")
            continue

        thumb_name = (meta.get("thumbnail_file") or meta.get("thumbnail") or "").strip() or None
        thumb_file_meta: dict[str, Any] | None = None
        if thumb_name:
            thumb_file_meta = images_by_name.get(thumb_name.lower())
            if thumb_file_meta is None:
                warnings.append(f"Thumbnail '{thumb_name}' referenced by '{v_name}' not found in Export folder; proceeding without it.")
        else:
            thumb_file_meta = images_by_stem.get(v_stem)
            if thumb_file_meta:
                thumb_name = thumb_file_meta["name"]

        overrides = meta.get("per_page_overrides") or {}
        if not isinstance(overrides, dict):
            overrides = {}

        jobs.append(
            VideoJob(
                drive_file_id=v_id,
                file_name=v_name,
                mime_type=video.get("mimeType") or "video/mp4",
                page_slots=page_slots,
                video_type=(meta.get("type") or meta.get("video_type") or "auto").strip().lower(),
                title=(meta.get("title") or "").strip(),
                description=(meta.get("description") or meta.get("caption") or "").strip(),
                scheduled_time_raw=meta.get("scheduled_time"),
                thumbnail_file=thumb_name,
                sidecar_file_id=sidecar_id,
                thumbnail_file_id=thumb_file_meta["id"] if thumb_file_meta else None,
                per_page_overrides={k.lower(): v for k, v in overrides.items() if isinstance(v, dict)},
                metadata_source=source_label,
            )
        )

    return jobs, warnings


def normalize_match_text(text: str) -> str:
    """Normalize titles/captions for duplicate detection against existing Facebook posts."""
    if not text:
        return ""
    cleaned = re.sub(r"#[A-Za-z0-9_]+", " ", text.lower())
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def is_duplicate_of_existing(
    title: str,
    description: str,
    existing_items: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """Return the matching Facebook media item if title/caption already exists on the Page."""
    norm_title = normalize_match_text(title)
    norm_desc = normalize_match_text(description)
    desc_prefix = norm_desc[:80].strip()

    for item in existing_items:
        ex_title = normalize_match_text(item.get("title") or "")
        ex_desc = normalize_match_text(item.get("description") or "")

        if len(norm_title) >= 15:
            if ex_title and norm_title == ex_title:
                return item
            if ex_desc and norm_title in ex_desc:
                return item
        if len(ex_title) >= 25 and norm_desc and ex_title in norm_desc:
            return item
        if len(desc_prefix) >= 35 and ex_desc:
            ex_prefix = ex_desc[:80].strip()
            if desc_prefix == ex_prefix or desc_prefix in ex_desc:
                return item
    return None


def natural_sort_key(name: str) -> list[Any]:
    """Sort names like video_1, video_2, video_10 in numeric order."""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", name)]


def unescape_google_markdown(text: str) -> str:
    """Normalize Google Docs Markdown/plain exports by removing escapes and sentinel chars."""
    cleaned = text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("\uec03", "").replace("\uec02", "")
    return re.sub(r"\\([!#()*+\-./:<=>?@[\\\]^_`{|}~])", r"\1", cleaned)


def _clean_metadata_block(raw: str) -> str:
    """Extract clean copy-ready text from a markdown section body."""
    fence_match = re.search(r"```[a-zA-Z0-9_-]*\n(.*?)```", raw, flags=re.DOTALL)
    body = fence_match.group(1) if fence_match else raw
    body = unescape_google_markdown(body)

    lines: list[str] = []
    for line in body.split("\n"):
        stripped = line.strip()
        if stripped in {"---", "***", "___"}:
            continue
        if stripped.startswith("*(") and stripped.endswith(")*"):
            continue
        lines.append(line.rstrip())

    text = "\n".join(lines).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text


def parse_markdown_metadata(md_text: str, fallback_title: str = "") -> dict[str, str]:
    """Parse per-video metadata.md (Google Doc or raw Markdown) into title/description/pinned_comment."""
    normalized = md_text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    normalized = normalized.replace("\uec03", "").replace("\uec02", "")

    sections: list[tuple[str, str]] = []
    current_heading = ""
    current_lines: list[str] = []
    in_fence = False

    for line in normalized.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            current_lines.append(line)
            continue
        heading_line = re.sub(r"^((?:\\#){1,4})(?=\s)", lambda m: m.group(1).replace("\\", ""), line)
        heading_match = None if in_fence else re.match(r"^(#{1,4})\s+(.+?)\s*$", heading_line)
        if heading_match:
            sections.append((current_heading, "\n".join(current_lines)))
            current_heading = unescape_google_markdown(heading_match.group(2)).strip()
            current_lines = []
        else:
            current_lines.append(line)
    sections.append((current_heading, "\n".join(current_lines)))

    # Fallback for Google Docs exported without Markdown '#' headings, e.g.:
    # "1. Viral Title (Plain Text — Ready to Copy) Can You Lock..."
    if not any(h for h, _ in sections):
        num_pattern = re.compile(
            r"^\s*(?:\*\*)?\d+[.)]\s+"
            r"("
            r"(?:Viral\s+|Primary\s+|Plain-Text\s+|Ready-to-Copy\s+)?Titles?"
            r"|(?:Copy-Box\s+|Ready-to-Copy(?:\s+Social)?\s+)?Caption"
            r"|Pinned\s+(?:First\s+)?Comment"
            r"|(?:[0-9]+-Tier\s+)?(?:USA\s+)?Hashtags?(?:\s+Matrix)?"
            r"|(?:USA\s+)?SEO\s+Keywords?"
            r"|Peak\s+(?:USA\s+)?Posting\s+Times?"
            r"|Production(?:\s*&\s*[\w.]+\s+Technical)?\s+Specs?"
            r"|scheduled_time"
            r")"
            r"(?:\s*\([^)]*\))?"
            r"\s*(?::\s*\*\*|\*\*\s*:?|:)?\s*(.*)$",
            flags=re.IGNORECASE,
        )
        numbered_sections: list[tuple[str, str]] = []
        num_heading = ""
        num_lines: list[str] = []
        for line in normalized.split("\n"):
            plain_line = unescape_google_markdown(line).strip()
            m_num = num_pattern.match(plain_line)
            if m_num:
                numbered_sections.append((num_heading, "\n".join(num_lines)))
                num_heading = m_num.group(1).strip()
                rest = m_num.group(2).strip()
                num_lines = [rest] if rest else []
            else:
                num_lines.append(line)
        numbered_sections.append((num_heading, "\n".join(num_lines)))
        if any(h for h, _ in numbered_sections):
            sections = numbered_sections

    colon_pattern = re.compile(
        r"^\s*(?:\*\*)?"
        r"("
        r"(?:Viral\s+|Primary\s+|Facebook\s+|Reel\s+|Plain-Text\s+|Ready-to-Copy\s+)?Titles?"
        r"|(?:Facebook\s+|Reel\s+|Social\s+|Copy-Box\s+|Ready-to-Copy\s+)?Captions?"
        r"|Descriptions?"
        r"|Pinned\s+(?:First\s+)?Comments?"
        r"|(?:[0-9]+-Tier\s+)?(?:USA\s+)?Hashtags?(?:\s+Matrix)?"
        r"|Schedule"
        r"|Topic"
        r"|Video"
        r")"
        r"(?:\*\*)?\s*:\s*(.*)$",
        flags=re.IGNORECASE,
    )
    expanded_sections: list[tuple[str, str]] = []
    for heading, body in sections:
        h_low = heading.lower()
        is_known_heading = any(
            k in h_low for k in ("title", "caption", "description", "pinned", "hashtag", "facebook", "instagram", "youtube", "schedule")
        )
        body_has_colon = any(colon_pattern.match(l.strip()) for l in body.split("\n"))
        if not is_known_heading and body_has_colon:
            cur_h = heading
            cur_b: list[str] = []
            for line in body.split("\n"):
                m_c = colon_pattern.match(line.strip())
                if m_c:
                    expanded_sections.append((cur_h, "\n".join(cur_b)))
                    cur_h = m_c.group(1).strip()
                    rest = m_c.group(2).strip()
                    cur_b = [rest] if rest else []
                else:
                    cur_b.append(line)
            expanded_sections.append((cur_h, "\n".join(cur_b)))
        else:
            expanded_sections.append((heading, body))
    sections = expanded_sections

    title = ""
    h1_title = ""
    yt_inline_title = ""
    fb_title = ""
    description = ""
    ig_description = ""
    fb_description = ""
    pinned_comment = ""
    hashtag_pool: list[str] = []
    scheduled_time = ""

    generic_h1_words = ("metadata", "upload guide", "instructions", "checklist", "daily plan", "schedule", "video plan")
    for line in normalized.split("\n"):
        if line.strip().startswith("```"):
            break
        m_h1 = re.match(r"^#\s+(.+?)\s*$", line)
        if m_h1:
            candidate = unescape_google_markdown(m_h1.group(1)).replace("**", "").strip()
            if candidate and not any(w in candidate.lower() for w in generic_h1_words):
                h1_title = candidate
            break

    def _clean_title_line(raw_title: str) -> str:
        t = unescape_google_markdown(raw_title).strip()
        t = re.sub(r"^\d+[.)]\s+", "", t).strip()
        t = re.sub(
            r"\s*\*?\(\d+\s*chars?\)\*?\s*(?:[—–-]\s*\*?\*?SELECTED\*?\*?)?$",
            "",
            t,
            flags=re.IGNORECASE,
        ).strip()
        t = re.sub(r"\s*\*?\((?:recommended|selected|primary)\)\*?\s*$", "", t, flags=re.IGNORECASE).strip()
        t = t.replace("**", "").replace("__", "").strip("`").strip()
        if t.startswith("*") and t.endswith("*") and len(t) > 2:
            t = t[1:-1].strip()
        t = re.sub(r"\s*#shorts(?:feed)?\b", "", t, flags=re.IGNORECASE).strip()
        t = re.sub(r"\s{2,}", " ", t)
        return t

    for heading, body in sections:
        h_low = heading.lower()
        if not heading:
            continue
        is_instruction_heading = any(
            word in h_low for word in ("checklist", "upload guide", "instructions", "workflow", "settings", "schedule")
        )
        if "facebook" in h_low and ("reel" in h_low or "caption" in h_low or "post" in h_low) and not is_instruction_heading:
            fb_title_match = re.search(
                r"\*\*(?:Reel\s+)?Title[^*]*:\*\*\s*(?:```[a-zA-Z0-9_-]*\n(.*?)```|([^\n]+))",
                body,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if fb_title_match and not fb_title:
                fb_title = _clean_title_line(fb_title_match.group(1) or fb_title_match.group(2) or "")
            fb_cap_match = re.search(
                r"\*\*(?:Facebook\s+)?Caption[^*]*:\*\*\s*(```[a-zA-Z0-9_-]*\n.*?```|.+)",
                body,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if fb_cap_match and not fb_description:
                fb_description = _clean_metadata_block(fb_cap_match.group(1))
            elif not fb_description:
                cleaned_body = _clean_metadata_block(body)
                if cleaned_body and not re.match(r"^\*\*(?:Page|Channel|Account|Platform)\b", cleaned_body, flags=re.IGNORECASE):
                    fb_description = cleaned_body
            continue
        if "instagram" in h_low and ("reel" in h_low or "caption" in h_low) and not is_instruction_heading:
            ig_cap_match = re.search(
                r"\*\*(?:Instagram\s+)?Caption[^*]*:\*\*\s*(```[a-zA-Z0-9_-]*\n.*?```|.+)",
                body,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if ig_cap_match and not ig_description:
                ig_description = _clean_metadata_block(ig_cap_match.group(1))
            elif not ig_description:
                ig_description = _clean_metadata_block(body)
            continue
        if "youtube" in h_low and not yt_inline_title:
            yt_t_match = re.search(
                r"\*\*Title[^*]*:\*\*\s*(?:```[a-zA-Z0-9_-]*\n(.*?)```|([^\n]+))",
                body,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if yt_t_match:
                yt_inline_title = _clean_title_line(yt_t_match.group(1) or yt_t_match.group(2) or "")
        if not title and "title" in h_low and "subtitle" not in h_low:
            candidate = _clean_metadata_block(body)
            primary_match = re.search(
                r"Primary Title:\s*(.+?)(?=\s+Alternative Title\s*\d*:|\n|$)",
                candidate,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if primary_match:
                candidate = primary_match.group(1).strip()
            else:
                # Keep only the first non-empty line for titles
                first_lines = [ln.strip() for ln in candidate.split("\n") if ln.strip()]
                candidate = first_lines[0] if first_lines else ""
            title = _clean_title_line(candidate)
        elif ("caption" in h_low or "description" in h_low) and "page bio" not in h_low and not is_instruction_heading:
            if not description and "instagram" not in h_low:
                description = _clean_metadata_block(body)
            elif not description:
                description = _clean_metadata_block(body)
        elif not pinned_comment and "pinned" in h_low and "comment" in h_low:
            cleaned_pin = _clean_metadata_block(body)
            pin_lines = [
                ln for ln in cleaned_pin.split("\n")
                if not re.match(r"^\s*Algorithm\s+Note\s*:", ln, flags=re.IGNORECASE)
            ]
            pinned_comment = "\n".join(pin_lines).strip()
        elif "hashtag" in h_low and "caption" not in h_low:
            for tag in re.findall(r"#[A-Za-z0-9_]+", unescape_google_markdown(body)):
                if tag.lower() not in {existing.lower() for existing in hashtag_pool}:
                    hashtag_pool.append(tag)
        elif not scheduled_time and ("scheduled_time" in h_low or h_low == "schedule"):
            scheduled_time = _clean_metadata_block(body)

    if fb_title:
        title = fb_title.strip()
    elif not title and yt_inline_title:
        title = yt_inline_title.strip()
    elif not title and h1_title:
        title = h1_title.strip()

    if fb_description and re.match(r"^same\b.*\binstagram\b", fb_description, flags=re.IGNORECASE):
        fb_description = ig_description or description

    if fb_description:
        description = fb_description
    elif not description and ig_description:
        description = ig_description

    if description and "#" not in description and hashtag_pool:
        description = f"{description}\n\n{' '.join(hashtag_pool[:6])}"

    if not title and fallback_title:
        title = fallback_title.strip()

    title = title.replace("**", "").replace("__", "").strip()
    description = re.sub(r"[ \t]*#shorts(?:feed)?\b[ \t]*", " ", description, flags=re.IGNORECASE)
    description = re.sub(r"[ \t]+\n", "\n", description)
    description = re.sub(r"\n[ \t]+", "\n", description)
    description = description.replace("**", "").strip()
    pinned_comment = pinned_comment.replace("**", "").strip()

    return {
        "title": title,
        "description": description,
        "pinned_comment": pinned_comment,
        "scheduled_time": scheduled_time,
    }


def _video_priority(file_meta: dict[str, Any]) -> tuple[int, int, str]:
    name = (file_meta.get("name") or "").lower()
    stem = Path(name).stem
    if stem == "final":
        return (3, 0, name)
    ver_match = re.search(r"final[_-]?v(\d+)", stem)
    if ver_match:
        return (2, int(ver_match.group(1)), name)
    if stem.startswith("final"):
        return (1, 0, name)
    return (0, 0, name)


def _thumb_priority(file_meta: dict[str, Any]) -> tuple[int, int, str]:
    name = (file_meta.get("name") or "").lower()
    stem = Path(name).stem
    ver_thumb = re.search(r"thumbnail[_-]?v(\d+)", stem)
    if ver_thumb:
        return (4, int(ver_thumb.group(1)), name)
    if stem == "thumbnail":
        return (3, 0, name)
    ver_cover = re.search(r"cover[_-]?v(\d+)", stem)
    if ver_cover:
        return (2, int(ver_cover.group(1)), name)
    if stem == "cover":
        return (1, 0, name)
    return (0, 0, name)


def select_video_and_thumbnail(
    folder_files: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
    """Select the primary video, optional thumbnail/cover, and metadata file from a video_N folder."""
    videos = [f for f in folder_files if is_video_file(f)]
    images = [f for f in folder_files if is_image_file(f)]
    meta_candidates = [
        f
        for f in folder_files
        if (f.get("name") or "").lower() in {"metadata.md", "metadata"}
        or (
            (f.get("mimeType") or "") == GOOGLE_DOC_MIME
            and "metadata" in (f.get("name") or "").lower()
        )
    ]

    video = max(videos, key=_video_priority) if videos else None
    thumb = max(images, key=_thumb_priority) if images else None
    meta_file = sorted(meta_candidates, key=lambda x: (x.get("name") or "").lower())[0] if meta_candidates else None
    return video, thumb, meta_file


def generate_next_slots(
    schedule_times: list[str],
    existing_timestamps: list[int],
    tz_name: str = DEFAULT_TIMEZONE,
    now_ts: int | None = None,
    days_ahead: int = DEFAULT_SCHEDULE_DAYS_AHEAD,
    max_slots: int = DEFAULT_MAX_UPLOADS_PER_PAGE,
    max_lead_seconds: int = MAX_REEL_LEAD_SECONDS,
) -> list[int]:
    """Generate upcoming free Unix timestamps for daily HH:MM slots in tz_name."""
    if not schedule_times or max_slots <= 0:
        return []

    parsed_hhmm: list[tuple[int, int]] = []
    for raw in schedule_times:
        match = re.match(r"^(\d{1,2}):(\d{2})$", raw.strip())
        if not match:
            raise ValueError(f"Invalid schedule time '{raw}'. Use HH:MM (24-hour format).")
        hour, minute = int(match.group(1)), int(match.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"Out-of-range schedule time '{raw}'.")
        parsed_hhmm.append((hour, minute))
    parsed_hhmm.sort()

    current = int(time.time()) if now_ts is None else int(now_ts)
    min_ts = current + RECOMMENDED_LEAD_SECONDS
    max_ts = current + min(days_ahead * 86400, max_lead_seconds)
    tz = ZoneInfo(tz_name)
    start_date = datetime.fromtimestamp(current, tz=tz).date()

    slots: list[int] = []
    for day_offset in range(days_ahead + 2):
        day = start_date + timedelta(days=day_offset)
        for hour, minute in parsed_hhmm:
            candidate_dt = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
            candidate_ts = int(candidate_dt.astimezone(timezone.utc).timestamp())
            if candidate_ts < min_ts:
                continue
            if candidate_ts > max_ts:
                return slots
            if any(abs(candidate_ts - used) < SLOT_CONFLICT_SECONDS for used in existing_timestamps):
                continue
            slots.append(candidate_ts)
            if len(slots) >= max_slots:
                return slots

    return slots


def detect_video_type(video_path: Path, requested_type: str, default_type: str = "auto") -> str:
    """Resolve 'reel' vs 'video'. Explicit value wins; 'auto' inspects with ffprobe if present."""
    choice = (requested_type or default_type or "auto").strip().lower()
    if choice in {"reel", "video"}:
        return choice

    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-select_streams", "v:0",
                "-show_entries", "stream=width,height:format=duration",
                "-of", "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info = json.loads(proc.stdout)
            stream = (info.get("streams") or [{}])[0]
            width = int(stream.get("width") or 0)
            height = int(stream.get("height") or 0)
            duration = float((info.get("format") or {}).get("duration") or 0.0)
            if width > 0 and height > width and 3.0 <= duration <= 90.0:
                ratio = height / width
                if 1.5 <= ratio <= 2.1:
                    return "reel"
            return "video"
    except FileNotFoundError:
        print("  [info] ffprobe not installed; auto-type defaults to 'video'. Set \"type\": \"reel\" explicitly for Reels.")
    except Exception as exc:
        print(f"  [warn] ffprobe failed ({exc}); defaulting auto-type to 'video'.")

    return "video"


class DriveClient:
    """Minimal Google Drive v3 client authenticated via Service Account JSON."""

    SCOPES = ["https://www.googleapis.com/auth/drive"]

    def __init__(self, service_account_raw: str):
        from google.oauth2 import service_account
        from googleapiclient.discovery import build

        raw = service_account_raw.strip()
        if raw.startswith("{"):
            info = json.loads(raw)
        else:
            info = json.loads(Path(raw).read_text(encoding="utf-8"))

        creds = service_account.Credentials.from_service_account_info(info, scopes=self.SCOPES)
        self.service = build("drive", "v3", credentials=creds, cache_discovery=False)

    def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page_token: str | None = None
        query = f"'{folder_id}' in parents and trashed = false and mimeType != '{GOOGLE_FOLDER_MIME}'"
        while True:
            resp = (
                self.service.files()
                .list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType, size, parents)",
                    pageSize=100,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
            results.extend(resp.get("files", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return results

    def list_subfolders(self, folder_id: str) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        page_token: str | None = None
        query = f"'{folder_id}' in parents and trashed = false and mimeType = '{GOOGLE_FOLDER_MIME}'"
        while True:
            resp = (
                self.service.files()
                .list(
                    q=query,
                    fields="nextPageToken, files(id, name, mimeType, parents)",
                    pageSize=100,
                    pageToken=page_token,
                    supportsAllDrives=True,
                    includeItemsFromAllDrives=True,
                )
                .execute()
            )
            results.extend(resp.get("files", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return results

    def download_bytes(self, file_id: str) -> bytes:
        from googleapiclient.http import MediaIoBaseDownload

        buf = io.BytesIO()
        req = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        downloader = MediaIoBaseDownload(buf, req)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        return buf.getvalue()

    def export_sheet_csv(self, file_id: str) -> str:
        data = self.service.files().export_media(fileId=file_id, mimeType="text/csv").execute()
        return data.decode("utf-8-sig")

    def export_doc_markdown(self, file_id: str) -> str:
        data = self.service.files().export_media(fileId=file_id, mimeType="text/markdown").execute()
        return data.decode("utf-8-sig")

    def download_to_file(self, file_id: str, dest: Path) -> None:
        from googleapiclient.http import MediaIoBaseDownload

        dest.parent.mkdir(parents=True, exist_ok=True)
        req = self.service.files().get_media(fileId=file_id, supportsAllDrives=True)
        with open(dest, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, req, chunksize=CHUNK_SIZE_BYTES)
            done = False
            while not done:
                _, done = downloader.next_chunk()

    def move_to_folder(self, file_id: str, target_folder_id: str, current_parents: list[str] | None = None) -> None:
        remove_parents = ",".join(p for p in (current_parents or []) if p != target_folder_id)
        kwargs: dict[str, Any] = {
            "fileId": file_id,
            "addParents": target_folder_id,
            "fields": "id, parents",
            "supportsAllDrives": True,
        }
        if remove_parents:
            kwargs["removeParents"] = remove_parents
        self.service.files().update(**kwargs).execute()


class MetaGraphClient:
    """Official Meta Graph API v27.0 client for Facebook Page video & Reel scheduling."""

    def __init__(self, version: str = DEFAULT_GRAPH_VERSION, app_id: str = "", app_secret: str = ""):
        import requests

        self.requests = requests
        self.version = version
        self.graph_base = f"https://graph.facebook.com/{version}"
        self.rupload_base = f"https://rupload.facebook.com/video-upload/{version}"
        self.app_id = app_id.strip()
        self.app_secret = app_secret.strip()

    def _inspect_usage_headers(self, headers: Any) -> None:
        for header_name in ("X-Business-Use-Case-Usage", "X-App-Usage"):
            raw = headers.get(header_name)
            if not raw:
                continue
            try:
                parsed = json.loads(raw)
                values: list[int] = []
                if isinstance(parsed, dict):
                    for v in parsed.values():
                        if isinstance(v, (int, float)):
                            values.append(int(v))
                        elif isinstance(v, list):
                            for entry in v:
                                if isinstance(entry, dict):
                                    for metric in ("call_count", "total_cputime", "total_time"):
                                        if isinstance(entry.get(metric), (int, float)):
                                            values.append(int(entry[metric]))
                if values and max(values) >= 85:
                    print(f"  [warn] Meta {header_name} reached {max(values)}%; pausing 10s.")
                    time.sleep(10)
            except Exception:
                pass

    def _raise_if_error(self, resp: Any, secrets_to_hide: list[str]) -> dict[str, Any]:
        self._inspect_usage_headers(resp.headers)
        try:
            body = resp.json()
        except Exception:
            body = {"raw_text": resp.text[:400]}

        if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
            err = body.get("error", {}) if isinstance(body, dict) else {}
            code = err.get("code")
            subcode = err.get("error_subcode")
            raw_msg = err.get("message") or str(body)
            safe_msg = redact_secrets(raw_msg, secrets_to_hide)
            raise MetaAPIError(
                f"Meta Graph API error (HTTP {resp.status_code}, code={code}, subcode={subcode}): {safe_msg}",
                code=code,
                subcode=subcode,
                category=classify_meta_error(code),
            )
        return body

    def check_page_token(self, page: PageConfig) -> dict[str, Any]:
        secrets = [page.token, self.app_secret]
        resp = self.requests.get(
            f"{self.graph_base}/{page.page_id}",
            params={"fields": "id,name", "access_token": page.token},
            timeout=30,
        )
        page_info = self._raise_if_error(resp, secrets)

        sched_resp = self.requests.get(
            f"{self.graph_base}/{page.page_id}/scheduled_posts",
            params={"limit": 1, "access_token": page.token},
            timeout=30,
        )
        self._raise_if_error(sched_resp, secrets)

        result: dict[str, Any] = {
            "slot": page.slot,
            "page_id": page_info.get("id", page.page_id),
            "page_name": page_info.get("name", page.name),
            "token_masked": mask_token(page.token),
            "read_only_ok": True,
        }

        if self.app_id and self.app_secret:
            dbg_resp = self.requests.get(
                f"{self.graph_base}/debug_token",
                params={
                    "input_token": page.token,
                    "access_token": f"{self.app_id}|{self.app_secret}",
                },
                timeout=30,
            )
            dbg_body = self._raise_if_error(dbg_resp, secrets).get("data", {})
            result["is_valid"] = dbg_body.get("is_valid")
            result["type"] = dbg_body.get("type")
            result["expires_at"] = dbg_body.get("expires_at")
            result["never_expires"] = dbg_body.get("expires_at") == 0
            result["scopes"] = dbg_body.get("scopes", [])

        return result

    def verify_page_accessible(self, page: PageConfig) -> None:
        """Lightweight read-only check; raises MetaAPIError if Page is deleted or inaccessible."""
        secrets = [page.token, self.app_secret]
        resp = self.requests.get(
            f"{self.graph_base}/{page.page_id}",
            params={"fields": "id,name", "access_token": page.token},
            timeout=30,
        )
        self._raise_if_error(resp, secrets)

    def list_live_page_ids(self, user_token: str) -> tuple[set[str] | None, str | None]:
        """Return currently accessible Page IDs from /me/accounts if FB_USER_TOKEN is set."""
        return page_cleanup.fetch_live_page_ids(
            self.requests,
            self.graph_base,
            user_token,
            secrets=[self.app_secret],
        )

    def _get_paginated(
        self,
        url: str,
        params: dict[str, Any],
        secrets: list[str],
        max_pages: int = 5,
    ) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_url: str | None = url
        next_params: dict[str, Any] | None = params
        for _ in range(max_pages):
            if not next_url:
                break
            resp = self.requests.get(next_url, params=next_params, timeout=30)
            body = self._raise_if_error(resp, secrets)
            items.extend(body.get("data") or [])
            next_url = (body.get("paging") or {}).get("next")
            next_params = None
        return items

    def list_existing_media(self, page: PageConfig, max_pages: int = 5) -> list[dict[str, Any]]:
        """Read-only fetch of existing Reels, videos, and scheduled posts for a Page."""
        secrets = [page.token, self.app_secret]
        by_id: dict[str, dict[str, Any]] = {}

        endpoints = [
            (
                "reel",
                f"{self.graph_base}/{page.page_id}/video_reels",
                {
                    "fields": "id,title,description,created_time,status,scheduled_publish_time",
                    "limit": 100,
                    "access_token": page.token,
                },
            ),
            (
                "video",
                f"{self.graph_base}/{page.page_id}/videos",
                {
                    "fields": "id,title,description,created_time,published,scheduled_publish_time",
                    "limit": 100,
                    "access_token": page.token,
                },
            ),
            (
                "scheduled_post",
                f"{self.graph_base}/{page.page_id}/scheduled_posts",
                {
                    "fields": "id,message,created_time,scheduled_publish_time",
                    "limit": 100,
                    "access_token": page.token,
                },
            ),
        ]

        for source, url, params in endpoints:
            try:
                rows = self._get_paginated(url, params, secrets, max_pages=max_pages)
            except MetaAPIError as exc:
                print(f"  [warn] {page.slot}: could not list /{source} ({exc.code}): {exc}")
                continue

            for row in rows:
                item_id = str(row.get("id") or "")
                if not item_id:
                    continue
                existing = by_id.get(item_id, {})
                title = (row.get("title") or existing.get("title") or "").strip()
                desc = (row.get("description") or row.get("message") or existing.get("description") or "").strip()
                sched_ts = row.get("scheduled_publish_time") or existing.get("scheduled_publish_time")
                if isinstance(sched_ts, str) and sched_ts.isdigit():
                    sched_ts = int(sched_ts)
                published = row.get("published")
                if published is None:
                    published = existing.get("published")
                if source == "scheduled_post":
                    published = False
                by_id[item_id] = {
                    "id": item_id,
                    "source": existing.get("source") or source,
                    "title": title,
                    "description": desc,
                    "created_time": row.get("created_time") or existing.get("created_time") or "",
                    "published": published,
                    "scheduled_publish_time": sched_ts,
                    "status": row.get("status") or existing.get("status"),
                }

        return sorted(by_id.values(), key=lambda x: x.get("created_time") or "", reverse=True)

    def upload_thumbnail(self, video_id: str, token: str, thumbnail_path: Path) -> str:
        if thumbnail_path.stat().st_size > MAX_THUMBNAIL_BYTES:
            return "skipped_too_large"
        with open(thumbnail_path, "rb") as fh:
            resp = self.requests.post(
                f"{self.graph_base}/{video_id}/thumbnails",
                data={"is_preferred": "true", "access_token": token},
                files={"source": (thumbnail_path.name, fh)},
                timeout=60,
            )
        self._raise_if_error(resp, [token, self.app_secret])
        return "uploaded"

    def schedule_video(
        self,
        page_id: str,
        token: str,
        video_path: Path,
        title: str,
        description: str,
        scheduled_ts: int,
        thumbnail_path: Path | None = None,
    ) -> tuple[str, str]:
        file_size = video_path.stat().st_size
        secrets = [token, self.app_secret]
        use_inline_thumb = (
            thumbnail_path is not None
            and thumbnail_path.exists()
            and thumbnail_path.stat().st_size <= MAX_THUMBNAIL_BYTES
        )

        if file_size <= MULTIPART_UPLOAD_LIMIT:
            data: dict[str, Any] = {
                "access_token": token,
                "published": "false",
                "scheduled_publish_time": str(scheduled_ts),
            }
            if title:
                data["title"] = title
            if description:
                data["description"] = description

            with open(video_path, "rb") as vf:
                files: dict[str, Any] = {"source": (video_path.name, vf)}
                tf = None
                try:
                    if use_inline_thumb and thumbnail_path is not None:
                        tf = open(thumbnail_path, "rb")
                        files["thumb"] = (thumbnail_path.name, tf)
                    resp = self.requests.post(
                        f"{self.graph_base}/{page_id}/videos",
                        data=data,
                        files=files,
                        timeout=300,
                    )
                finally:
                    if tf is not None:
                        tf.close()
            body = self._raise_if_error(resp, secrets)
            video_id = str(body["id"])
            thumb_status = "uploaded_inline" if use_inline_thumb else "none"
            return video_id, thumb_status

        # Chunked resumable upload for larger video files (> 20 MB)
        start_resp = self.requests.post(
            f"{self.graph_base}/{page_id}/videos",
            data={
                "upload_phase": "start",
                "file_size": str(file_size),
                "access_token": token,
            },
            timeout=60,
        )
        start_data = self._raise_if_error(start_resp, secrets)
        upload_session_id = start_data["upload_session_id"]
        video_id = str(start_data["video_id"])
        start_offset = int(start_data["start_offset"])
        end_offset = int(start_data["end_offset"])

        with open(video_path, "rb") as vf:
            while start_offset < end_offset:
                vf.seek(start_offset)
                chunk = vf.read(end_offset - start_offset)
                transfer_resp = self.requests.post(
                    f"{self.graph_base}/{page_id}/videos",
                    data={
                        "upload_phase": "transfer",
                        "upload_session_id": upload_session_id,
                        "start_offset": str(start_offset),
                        "access_token": token,
                    },
                    files={"video_file_chunk": ("chunk.mp4", chunk, "application/octet-stream")},
                    timeout=300,
                )
                transfer_data = self._raise_if_error(transfer_resp, secrets)
                start_offset = int(transfer_data["start_offset"])
                end_offset = int(transfer_data["end_offset"])

        finish_data: dict[str, Any] = {
            "upload_phase": "finish",
            "upload_session_id": upload_session_id,
            "published": "false",
            "scheduled_publish_time": str(scheduled_ts),
            "access_token": token,
        }
        if title:
            finish_data["title"] = title
        if description:
            finish_data["description"] = description

        finish_resp = self.requests.post(f"{self.graph_base}/{page_id}/videos", data=finish_data, timeout=120)
        self._raise_if_error(finish_resp, secrets)

        thumb_status = "none"
        if use_inline_thumb and thumbnail_path is not None:
            try:
                thumb_status = self.upload_thumbnail(video_id, token, thumbnail_path)
            except MetaAPIError as exc:
                print(f"  [warn] Video scheduled ({video_id}), but thumbnail upload failed: {exc}")
                thumb_status = f"failed:{exc.code}"
        return video_id, thumb_status

    def schedule_reel(
        self,
        page_id: str,
        token: str,
        video_path: Path,
        title: str,
        description: str,
        scheduled_ts: int,
        thumbnail_path: Path | None = None,
    ) -> tuple[str, str]:
        file_size = video_path.stat().st_size
        secrets = [token, self.app_secret]

        # Step 1: Initialize Reel upload session
        start_resp = self.requests.post(
            f"{self.graph_base}/{page_id}/video_reels",
            json={"upload_phase": "start", "access_token": token},
            timeout=60,
        )
        start_data = self._raise_if_error(start_resp, secrets)
        video_id = str(start_data["video_id"])

        # Step 2: Upload binary bytes to rupload.facebook.com
        with open(video_path, "rb") as vf:
            upload_resp = self.requests.post(
                f"{self.rupload_base}/{video_id}",
                headers={
                    "Authorization": f"OAuth {token}",
                    "offset": "0",
                    "file_size": str(file_size),
                    "Content-Type": "application/octet-stream",
                },
                data=vf,
                timeout=600,
            )
        self._raise_if_error(upload_resp, secrets)

        # Wait briefly for uploading_phase completion (bounded polling)
        for _ in range(12):
            st_resp = self.requests.get(
                f"{self.graph_base}/{video_id}",
                params={"fields": "status", "access_token": token},
                timeout=30,
            )
            st_data = self._raise_if_error(st_resp, secrets)
            status = st_data.get("status", {})
            upload_status = (status.get("uploading_phase") or {}).get("status")
            proc_err = (status.get("processing_phase") or {}).get("error")
            if proc_err:
                raise MetaAPIError(
                    f"Reel processing error for {video_id}: {redact_secrets(str(proc_err), secrets)}",
                    category="processing_error",
                )
            if upload_status == "complete":
                break
            time.sleep(5)

        # Step 3: Finish & schedule Reel
        finish_params: dict[str, Any] = {
            "access_token": token,
            "video_id": video_id,
            "upload_phase": "finish",
            "video_state": "SCHEDULED",
            "scheduled_publish_time": str(scheduled_ts),
        }
        if description:
            finish_params["description"] = description
        if title:
            finish_params["title"] = title

        finish_resp = self.requests.post(
            f"{self.graph_base}/{page_id}/video_reels",
            params=finish_params,
            timeout=120,
        )
        self._raise_if_error(finish_resp, secrets)

        # Optional best-effort thumbnail upload (Meta Reels custom cover support can vary)
        thumb_status = "none"
        if thumbnail_path is not None and thumbnail_path.exists():
            try:
                thumb_status = self.upload_thumbnail(video_id, token, thumbnail_path)
            except MetaAPIError as exc:
                print(
                    f"  [warn] Reel {video_id} scheduled successfully, but Meta rejected custom thumbnail "
                    f"(code={exc.code}). Continuing cleanly."
                )
                thumb_status = f"rejected:{exc.code}"

        return video_id, thumb_status


def _summarize_media_item(item: dict[str, Any]) -> str:
    raw_text = item.get("title") or item.get("description") or ""
    snippet = re.sub(r"\s+", " ", raw_text).strip()[:120]
    pub = item.get("published")
    sched_ts = item.get("scheduled_publish_time")
    if sched_ts:
        state_label = f"scheduled={sched_ts}"
    elif pub is False:
        state_label = "unpublished"
    else:
        state_label = "published"
    return (
        f"    - [{item.get('source')}] id={item.get('id')} {state_label} "
        f"created={item.get('created_time', '')} text={snippet!r}"
    )


def run_check_tokens(meta: MetaGraphClient, pages: list[PageConfig]) -> int:
    active = [p for p in pages if p.enabled and p.page_id and p.token]
    if not active:
        active = [p for p in pages if p.page_id and p.token]
    if not active:
        print("No Facebook Page credentials configured (FB_PAGE_*_ID / FB_PAGE_*_TOKEN).")
        return 1

    failures = 0
    for page in active:
        try:
            info = meta.check_page_token(page)
            expiry_note = ""
            if "never_expires" in info:
                expiry_note = f", never_expires={info['never_expires']}, scopes={info.get('scopes', [])}"
            mode_tag = "" if page.enabled else " [paused]"
            print(
                f"[PASS] {info['slot']}: {info['page_name']}{mode_tag} (ID={info['page_id']}, "
                f"token={info['token_masked']}{expiry_note})"
            )
            media = meta.list_existing_media(page)
            sched_count = sum(1 for m in media if m.get("scheduled_publish_time") or m.get("published") is False)
            pub_count = len(media) - sched_count
            print(f"  [EXISTING] {page.slot}: total={len(media)} (published={pub_count}, scheduled_or_unpub={sched_count})")
            for item in media[:60]:
                print(_summarize_media_item(item))
            if len(media) > 60:
                print(f"    ... ({len(media) - 60} more item(s) omitted)")
        except MetaAPIError as exc:
            print(f"[FAIL] {page.slot}: {exc}")
            failures += 1
    return 1 if failures else 0


def _stop_and_purge_deleted_page(
    page: PageConfig,
    state: dict[str, Any],
    state_path: Path,
    already_done: set[str],
    dry_run: bool,
    reason: str,
) -> None:
    print(f"  [DELETED-PAGE] {page.slot}: {page.name} — stopping uploads/schedule ({reason}).")
    if dry_run:
        return
    slots = {page.slot}
    page_ids = {page.page_id} if page.page_id else set()
    sched_removed = page_cleanup.purge_pages_from_scheduled_log_data(state, slots, page_ids)
    if sched_removed:
        save_state(state_path, state)
        already_done.clear()
        already_done.update(scheduled_keys(state))
    counts = page_cleanup.purge_deleted_pages_data(
        [{"slot": page.slot, "page_id": page.page_id}],
        scheduled_log_path=None,  # Already updated & saved atomically from in-memory state
        replied_log_path=page_cleanup.DEFAULT_REPLIED_LOG if state_path == DEFAULT_STATE_PATH else None,
        stats_history_path=page_cleanup.DEFAULT_STATS_HISTORY if state_path == DEFAULT_STATE_PATH else None,
        page_stats_path=page_cleanup.DEFAULT_PAGE_STATS if state_path == DEFAULT_STATE_PATH else None,
    )
    print(
        f"  [PURGED] {page.slot}: scheduled={sched_removed}, "
        f"replied={counts['replied_removed']}, first_comments={counts['first_comments_removed']}, "
        f"history={counts['history_entries_removed']}, page_stats={counts['page_stats_removed']}"
    )


def run_per_page_queue(
    cfg: dict[str, Any],
    pages: list[PageConfig],
    drive: DriveClient,
    meta: MetaGraphClient | None,
    state: dict[str, Any],
    state_path: Path,
    tz_name: str,
    dry_run: bool,
) -> int:
    already_done = scheduled_keys(state)
    days_ahead = int(cfg.get("schedule_days_ahead", DEFAULT_SCHEDULE_DAYS_AHEAD))
    max_per_page = int(cfg.get("max_uploads_per_page_per_run", DEFAULT_MAX_UPLOADS_PER_PAGE))
    enabled_pages = [p for p in pages if p.enabled and p.export_folder_id]

    live_page_ids: set[str] | None = None
    user_token = os.environ.get("FB_USER_TOKEN", "").strip()
    if meta is not None and user_token:
        live_page_ids, disc_err = meta.list_live_page_ids(user_token)
        if disc_err:
            print(f"[warn] /me/accounts check failed in scheduler (continuing with per-Page checks): {disc_err}")
        else:
            print(f"[DISCOVERY] /me/accounts ok: {len(live_page_ids or set())} live Page(s).")

    failures = 0
    scheduled_count = 0
    preview_count = 0
    skipped_existing_count = 0
    removed_count = 0

    with tempfile.TemporaryDirectory(prefix="fb_sched_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        for page in enabled_pages:
            print(f"\n=== {page.slot}: {page.name} (folder={page.export_folder_id}) ===")
            if live_page_ids is not None and page.page_id and page.page_id not in live_page_ids:
                _stop_and_purge_deleted_page(
                    page, state, state_path, already_done, dry_run,
                    reason="not returned by /me/accounts",
                )
                removed_count += 1
                continue

            existing_fb_media: list[dict[str, Any]] = []
            if meta is not None and page.page_id and page.token:
                try:
                    meta.verify_page_accessible(page)
                except MetaAPIError as exc:
                    if page_cleanup.is_page_deleted_or_inaccessible(exc.code, exc.subcode, str(exc)):
                        _stop_and_purge_deleted_page(
                            page, state, state_path, already_done, dry_run,
                            reason=str(exc),
                        )
                        removed_count += 1
                        continue
                    print(f"  [error] {page.slot}: access check failed: {exc}")
                    failures += 1
                    continue
                existing_fb_media = meta.list_existing_media(page)
                print(f"  Found {len(existing_fb_media)} existing Reel(s)/video(s)/scheduled post(s) on Facebook.")

            existing_ts = [
                int(entry["scheduled_publish_time"])
                for entry in state.get("scheduled", [])
                if entry.get("page_slot") == page.slot and entry.get("scheduled_publish_time")
            ]
            for item in existing_fb_media:
                sched_ts = item.get("scheduled_publish_time")
                if isinstance(sched_ts, int):
                    existing_ts.append(sched_ts)

            max_lead = MAX_REEL_LEAD_SECONDS if page.default_type == "reel" else MAX_VIDEO_LEAD_SECONDS
            try:
                slots = generate_next_slots(
                    page.schedule_times,
                    existing_ts,
                    tz_name=tz_name,
                    days_ahead=days_ahead,
                    max_slots=max_per_page,
                    max_lead_seconds=max_lead,
                )
            except ValueError as exc:
                print(f"  [error] {page.slot}: {exc}")
                failures += 1
                continue

            if not slots:
                print(f"  [info] No free slots in the next {days_ahead} day(s); buffer is full.")
                continue

            subfolders = sorted(
                drive.list_subfolders(page.export_folder_id),
                key=lambda f: natural_sort_key(f.get("name") or ""),
            )
            print(
                f"  Found {len(subfolders)} subfolder(s); "
                f"{len(slots)} free slot(s) queued (cap={max_per_page}/run, window={days_ahead}d)."
            )

            slot_idx = 0
            for subfolder in subfolders:
                if slot_idx >= len(slots):
                    break

                sub_name = (subfolder.get("name") or "").strip()
                num_match = re.match(r"^video[\s_-]*(\d+)(?:\b|[_-])", sub_name, flags=re.IGNORECASE)
                if not num_match or int(num_match.group(1)) < page.start_from_video:
                    continue

                sub_files = drive.list_folder(subfolder["id"])
                video_meta, thumb_meta, doc_meta = select_video_and_thumbnail(sub_files)
                if video_meta is None:
                    print(f"  [skip] '{sub_name}': no video file found.")
                    continue

                video_id_key = f"{video_meta['id']}:{page.slot}"
                if video_id_key in already_done:
                    continue

                if doc_meta is None:
                    print(f"  [error] '{sub_name}': missing metadata.md; stopping queue for {page.slot} to preserve order.")
                    failures += 1
                    break

                try:
                    if (doc_meta.get("mimeType") or "") == GOOGLE_DOC_MIME:
                        raw_md = drive.export_doc_markdown(doc_meta["id"])
                    else:
                        raw_md = drive.download_bytes(doc_meta["id"]).decode("utf-8-sig")
                except Exception as exc:
                    print(f"  [error] '{sub_name}': could not read metadata '{doc_meta.get('name')}': {exc}")
                    failures += 1
                    break

                parsed = parse_markdown_metadata(raw_md)
                title = parsed["title"]
                description = parsed["description"]
                pinned_comment = parsed["pinned_comment"]
                if not title and not description:
                    print(f"  [error] '{sub_name}': parsed empty title and caption from metadata; stopping {page.slot}.")
                    failures += 1
                    break

                if existing_fb_media:
                    dup_match = is_duplicate_of_existing(title, description, existing_fb_media)
                    if dup_match is not None:
                        skipped_existing_count += 1
                        print(
                            f"  [skip-existing] {sub_name}/{video_meta['name']}: already on Facebook "
                            f"(id={dup_match.get('id')}, source={dup_match.get('source')}, "
                            f"created={dup_match.get('created_time', '')})"
                        )
                        if not dry_run:
                            state["scheduled"].append(
                                {
                                    "drive_file_id": video_meta["id"],
                                    "file_name": video_meta["name"],
                                    "subfolder_name": sub_name,
                                    "page_slot": page.slot,
                                    "page_id": page.page_id,
                                    "fb_video_id": str(dup_match.get("id") or ""),
                                    "title": title,
                                    "source": "detected_on_facebook",
                                    "scheduled_publish_time": dup_match.get("scheduled_publish_time"),
                                    "detected_at_utc": datetime.now(timezone.utc).isoformat(),
                                }
                            )
                            already_done.add(video_id_key)
                            save_state(state_path, state)
                        continue

                scheduled_ts = slots[slot_idx]
                effective_type = page.default_type if page.default_type in {"reel", "video"} else "reel"
                win_status, win_msg = validate_schedule_window(scheduled_ts, effective_type)
                if win_status != "ok":
                    print(f"  [error] '{sub_name}': {win_msg}")
                    failures += 1
                    break

                thumb_name = thumb_meta.get("name") if thumb_meta else None
                if dry_run:
                    preview_count += 1
                    print(
                        f"  [dry-run OK] {sub_name}/{video_meta['name']}: type={effective_type}, "
                        f"time={format_ist(scheduled_ts, tz_name)}, title={title!r}, "
                        f"caption_chars={len(description)}, thumb={thumb_name or 'none'}, "
                        f"pinned_comment={'yes' if pinned_comment else 'no'}"
                    )
                    slot_idx += 1
                    continue

                if not page.page_id or not page.token:
                    print(f"  [error] {page.slot}: missing {page.page_id_env} or {page.token_env}.")
                    failures += 1
                    break

                local_video = tmp_dir / f"{page.slot}_{sub_name}_{Path(video_meta['name']).name}"
                local_thumb: Path | None = None
                try:
                    drive.download_to_file(video_meta["id"], local_video)
                    if thumb_meta:
                        local_thumb = tmp_dir / f"{page.slot}_{sub_name}_{Path(thumb_meta['name']).name}"
                        drive.download_to_file(thumb_meta["id"], local_thumb)
                except Exception as exc:
                    print(f"  [error] '{sub_name}': Drive download failed: {exc}")
                    failures += 1
                    break

                if page.default_type == "auto":
                    effective_type = detect_video_type(local_video, "auto", page.default_type)

                try:
                    if effective_type == "reel":
                        fb_video_id, thumb_status = meta.schedule_reel(
                            page.page_id, page.token, local_video, title, description, scheduled_ts, local_thumb
                        )
                    else:
                        fb_video_id, thumb_status = meta.schedule_video(
                            page.page_id, page.token, local_video, title, description, scheduled_ts, local_thumb
                        )
                except MetaAPIError as exc:
                    if page_cleanup.is_page_deleted_or_inaccessible(exc.code, exc.subcode, str(exc)):
                        _stop_and_purge_deleted_page(
                            page, state, state_path, already_done, dry_run,
                            reason=str(exc),
                        )
                        removed_count += 1
                        break
                    print(f"  [error] '{sub_name}': {exc}")
                    failures += 1
                    break
                finally:
                    for path in (local_video, local_thumb):
                        if path and path.exists():
                            path.unlink(missing_ok=True)

                record = {
                    "drive_file_id": video_meta["id"],
                    "file_name": video_meta["name"],
                    "subfolder_name": sub_name,
                    "page_slot": page.slot,
                    "page_id": page.page_id,
                    "video_type": effective_type,
                    "fb_video_id": fb_video_id,
                    "title": title,
                    "pinned_comment": pinned_comment,
                    "scheduled_publish_time": scheduled_ts,
                    "scheduled_time_local": format_ist(scheduled_ts, tz_name),
                    "scheduled_at_utc": datetime.now(timezone.utc).isoformat(),
                    "thumbnail_status": thumb_status,
                }
                state["scheduled"].append(record)
                already_done.add(video_id_key)
                save_state(state_path, state)
                scheduled_count += 1
                slot_idx += 1
                print(
                    f"  [OK] {sub_name}/{video_meta['name']}: scheduled {effective_type} "
                    f"fb_video_id={fb_video_id} for {record['scheduled_time_local']} (thumb={thumb_status})"
                )

    if dry_run:
        print(
            f"\nSummary: previewed={preview_count}, scheduled=0, "
            f"skipped_existing={skipped_existing_count}, removed_pages={removed_count}, failures={failures}, dry_run=True"
        )
    else:
        print(
            f"\nSummary: scheduled={scheduled_count}, "
            f"skipped_existing={skipped_existing_count}, removed_pages={removed_count}, failures={failures}, dry_run=False"
        )
    return 1 if failures else 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Schedule Google Drive videos to Facebook Pages via Meta Graph API v27.0.")
    parser.add_argument("--dry-run", action="store_true", help="Validate Drive files, metadata, and schedules without uploading.")
    parser.add_argument("--check-tokens", action="store_true", help="Run read-only Facebook token checks and exit.")
    parser.add_argument("--allow-unconfigured", action="store_true", help="Exit 0 with a message if required secrets are not yet set.")
    parser.add_argument("--config", type=Path, default=None, help="Path to pages.json config file.")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH, help="Path to scheduled_log.json state file.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    cfg, pages = load_config(args.config)
    tz_name = cfg.get("timezone", DEFAULT_TIMEZONE)
    graph_version = os.environ.get("GRAPH_API_VERSION", cfg.get("graph_api_version", DEFAULT_GRAPH_VERSION)).strip() or DEFAULT_GRAPH_VERSION
    app_id = os.environ.get("META_APP_ID", "")
    app_secret = os.environ.get("META_APP_SECRET", "")
    user_token = os.environ.get("FB_USER_TOKEN", "").strip()
    if user_token and not args.dry_run:
        pages = resolve_missing_page_tokens_from_user_token(
            pages, graph_version, user_token, app_secret=app_secret
        )

    export_folder_id = os.environ.get("GDRIVE_EXPORT_FOLDER_ID", "").strip()
    done_folder_id = os.environ.get("GDRIVE_DONE_FOLDER_ID", "").strip()
    sa_json = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON", "").strip()

    if args.check_tokens:
        missing_tokens = not any(p.page_id and p.token for p in pages)
        if missing_tokens and args.allow_unconfigured:
            print("Setup incomplete: add FB_PAGE_*_ID and FB_PAGE_*_TOKEN secrets in GitHub Settings -> Secrets -> Actions.")
            return 0
        meta = MetaGraphClient(version=graph_version, app_id=app_id, app_secret=app_secret)
        return run_check_tokens(meta, pages)

    per_page_mode = any(p.enabled and p.export_folder_id for p in pages)
    required_drive = [("GDRIVE_SERVICE_ACCOUNT_JSON", sa_json)]
    if not per_page_mode:
        required_drive.append(("GDRIVE_EXPORT_FOLDER_ID", export_folder_id))
    missing_drive = [name for name, val in required_drive if not val]
    if missing_drive:
        msg = f"Missing required Google Drive secret(s): {', '.join(missing_drive)}"
        if args.allow_unconfigured:
            print(f"{msg}. Add them in GitHub Settings -> Secrets and variables -> Actions.")
            return 0
        print(f"[ERROR] {msg}", file=sys.stderr)
        return 1

    if not args.dry_run and not any(p.page_id and p.token for p in pages):
        msg = "Missing Facebook Page secrets (FB_PAGE_*_ID / FB_PAGE_*_TOKEN)."
        if args.allow_unconfigured:
            print(f"{msg} Add them in GitHub Settings -> Secrets and variables -> Actions.")
            return 0
        print(f"[ERROR] {msg}", file=sys.stderr)
        return 1

    meta = MetaGraphClient(version=graph_version, app_id=app_id, app_secret=app_secret) if not args.dry_run else None
    state = load_state(args.state)
    drive = DriveClient(sa_json)

    if per_page_mode:
        return run_per_page_queue(
            cfg=cfg,
            pages=pages,
            drive=drive,
            meta=meta,
            state=state,
            state_path=args.state,
            tz_name=tz_name,
            dry_run=args.dry_run,
        )

    pages_by_slot = {p.slot: p for p in pages}
    already_done = scheduled_keys(state)
    files = drive.list_folder(export_folder_id)
    files_by_id = {f["id"]: f for f in files}
    print(f"Found {len(files)} file(s) in Drive Export folder.")

    sidecar_json: dict[str, dict[str, Any]] = {}
    csv_rows: dict[str, dict[str, Any]] = {}

    for f in files:
        name = (f.get("name") or "").strip()
        lower = name.lower()
        mime = f.get("mimeType") or ""
        try:
            if lower.endswith(".json") and lower not in {"scheduled_log.json", "pages.json"}:
                content = drive.download_bytes(f["id"]).decode("utf-8-sig")
                parsed = json.loads(content)
                if isinstance(parsed, dict):
                    sidecar_json[f["id"]] = parsed
            elif lower in CSV_META_NAMES:
                content = drive.download_bytes(f["id"]).decode("utf-8-sig")
                csv_rows.update(parse_csv_metadata(content))
            elif mime == GOOGLE_SHEET_MIME and Path(lower).stem in SHEET_META_NAMES:
                content = drive.export_sheet_csv(f["id"])
                csv_rows.update(parse_csv_metadata(content))
        except Exception as exc:
            print(f"[warn] Could not read metadata file '{name}': {exc}")

    jobs, warnings = build_jobs_from_drive_listing(files, sidecar_json, csv_rows, pages)
    for w in warnings:
        print(f"[warn] {w}")

    if not jobs:
        print("No runnable video jobs found.")
        return 0

    blocked_pages: set[str] = set()
    failures = 0
    scheduled_count = 0
    pending_thumb_ids: set[str] = set()
    completed_jobs: list[VideoJob] = []

    with tempfile.TemporaryDirectory(prefix="fb_sched_") as tmp_dir_str:
        tmp_dir = Path(tmp_dir_str)
        for job in jobs:
            pending_slots = [slot for slot in job.page_slots if f"{job.drive_file_id}:{slot}" not in already_done]
            if not pending_slots:
                print(f"[skip] '{job.file_name}' already scheduled on all target pages ({', '.join(job.page_slots)}).")
                completed_jobs.append(job)
                continue

            print(f"\nProcessing '{job.file_name}' ({job.metadata_source}) -> pages: {', '.join(pending_slots)}")
            local_video = tmp_dir / Path(job.file_name).name
            local_thumb: Path | None = None

            if not args.dry_run:
                drive.download_to_file(job.drive_file_id, local_video)
                if job.thumbnail_file_id and job.thumbnail_file:
                    local_thumb = tmp_dir / Path(job.thumbnail_file).name
                    drive.download_to_file(job.thumbnail_file_id, local_thumb)

            all_slots_succeeded = True
            for slot in pending_slots:
                page = pages_by_slot.get(slot)
                if page is None:
                    print(f"  [error] Page slot '{slot}' missing in config.")
                    all_slots_succeeded = False
                    failures += 1
                    continue
                if slot in blocked_pages:
                    print(f"  [skip] Page slot '{slot}' paused due to earlier token/policy error.")
                    all_slots_succeeded = False
                    continue

                override = job.per_page_overrides.get(slot.lower(), {})
                title = str(override.get("title", job.title)).strip()
                description = str(override.get("description", job.description)).strip()
                raw_time = override.get("scheduled_time", job.scheduled_time_raw)
                req_type = str(override.get("type", job.video_type or page.default_type)).strip().lower()

                try:
                    scheduled_ts = parse_scheduled_time(raw_time, tz_name)
                except ValueError as exc:
                    print(f"  [error] {slot}: {exc}")
                    all_slots_succeeded = False
                    failures += 1
                    continue

                effective_type = (
                    detect_video_type(local_video, req_type, page.default_type)
                    if not args.dry_run and local_video.exists()
                    else (req_type if req_type in {"reel", "video"} else "video")
                )

                win_status, win_msg = validate_schedule_window(scheduled_ts, effective_type)
                if win_status == "too_soon":
                    print(f"  [error] {slot}: {win_msg}")
                    all_slots_succeeded = False
                    failures += 1
                    continue
                if win_status == "too_far":
                    print(f"  [defer] {slot}: {win_msg}")
                    all_slots_succeeded = False
                    continue
                if win_msg:
                    print(f"  [warn] {slot}: {win_msg}")

                if args.dry_run:
                    print(
                        f"  [dry-run OK] {slot} ({page.name or page.page_id or 'unconfigured'}): "
                        f"type={effective_type}, time={format_ist(scheduled_ts, tz_name)}, "
                        f"title={title!r}, thumb={job.thumbnail_file or 'none'}"
                    )
                    continue

                if not page.page_id or not page.token:
                    print(f"  [error] {slot}: missing {page.page_id_env} or {page.token_env}.")
                    all_slots_succeeded = False
                    failures += 1
                    continue

                try:
                    if effective_type == "reel":
                        fb_video_id, thumb_status = meta.schedule_reel(
                            page.page_id, page.token, local_video, title, description, scheduled_ts, local_thumb
                        )
                    else:
                        fb_video_id, thumb_status = meta.schedule_video(
                            page.page_id, page.token, local_video, title, description, scheduled_ts, local_thumb
                        )
                except MetaAPIError as exc:
                    if page_cleanup.is_page_deleted_or_inaccessible(exc.code, exc.subcode, str(exc)):
                        _stop_and_purge_deleted_page(
                            page, state, args.state, already_done, args.dry_run,
                            reason=str(exc),
                        )
                        blocked_pages.add(slot)
                        all_slots_succeeded = False
                        continue
                    print(f"  [error] {slot}: {exc}")
                    if exc.category in {"token_invalid", "permission_error", "policy_block"}:
                        blocked_pages.add(slot)
                    all_slots_succeeded = False
                    failures += 1
                    continue

                record = {
                    "drive_file_id": job.drive_file_id,
                    "file_name": job.file_name,
                    "page_slot": slot,
                    "page_id": page.page_id,
                    "video_type": effective_type,
                    "fb_video_id": fb_video_id,
                    "scheduled_publish_time": scheduled_ts,
                    "scheduled_time_local": format_ist(scheduled_ts, tz_name),
                    "scheduled_at_utc": datetime.now(timezone.utc).isoformat(),
                    "thumbnail_status": thumb_status,
                }
                state["scheduled"].append(record)
                already_done.add(f"{job.drive_file_id}:{slot}")
                save_state(args.state, state)
                scheduled_count += 1
                print(
                    f"  [OK] {slot}: scheduled {effective_type} fb_video_id={fb_video_id} "
                    f"for {record['scheduled_time_local']} (thumb={thumb_status})"
                )

            if not args.dry_run:
                if all_slots_succeeded:
                    completed_jobs.append(job)
                elif job.thumbnail_file_id:
                    pending_thumb_ids.add(job.thumbnail_file_id)

    if not args.dry_run and done_folder_id and completed_jobs:
        for job in completed_jobs:
            ids_to_move = [job.drive_file_id]
            if job.sidecar_file_id:
                ids_to_move.append(job.sidecar_file_id)
            if job.thumbnail_file_id and job.thumbnail_file_id not in pending_thumb_ids:
                ids_to_move.append(job.thumbnail_file_id)
            for fid in ids_to_move:
                fmeta = files_by_id.get(fid)
                if not fmeta:
                    continue
                try:
                    drive.move_to_folder(fid, done_folder_id, fmeta.get("parents"))
                    print(f"  [moved] '{fmeta.get('name', fid)}' -> Done folder.")
                except Exception as exc:
                    print(f"  [warn] Could not move '{fmeta.get('name', fid)}' to Done folder: {exc}")

    print(f"\nSummary: scheduled={scheduled_count}, failures={failures}, dry_run={args.dry_run}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
