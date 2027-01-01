#!/usr/bin/env python3
"""Automated English Comment Reply Agent for all configured Facebook Pages.

Uses Meta Graph API v27.0 (requires pages_read_engagement, pages_read_user_content,
and pages_manage_engagement — already granted on all 5 Page tokens).

Safety features:
- Never replies to the Page's own comments or comments the Page already replied to.
- Persists replied comment IDs in state/replied_comments.json to avoid duplicates.
- Filters spam, phishing/links, crypto/WhatsApp scams, and abusive/toxic comments.
- Generates natural, varied, niche-aware English replies matched to each Page.
- Stops immediately on Meta policy block (code 368) or invalid token (code 190).
- Supports --dry-run to preview comments & replies without posting to Facebook.
- Never logs raw access tokens or secrets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import page_cleanup  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = REPO_ROOT / "config" / "pages.json"
DEFAULT_STATE_PATH = REPO_ROOT / "state" / "replied_comments.json"
SCHEDULED_LOG_PATH = REPO_ROOT / "state" / "scheduled_log.json"
IST = ZoneInfo("Asia/Kolkata")

DEFAULT_LOOKBACK_HOURS = 168  # Check comments from the last 7 days
DEFAULT_MAX_REPLIES_PER_PAGE = 20
DEFAULT_MAX_POSTS_PER_PAGE = 25

# Basic spam / scam / abusive patterns to ignore (never engage or amplify spam)
SPAM_PATTERNS = [
    r"https?://",
    r"www\.",
    r"\b(?:whatsapp|telegram|t\.me|wa\.me|dm me|inbox me|contact me)\b",
    r"\b(?:crypto|bitcoin|btc|usdt|forex|trading signal|invest now|guaranteed profit|cashapp|venmo|paypal)\b",
    r"\b(?:follow me|check my profile|sub4sub|free followers|buy followers|earn \$\d+)\b",
    r"\b(?:porn|xxx|nudes|sex chat|onlyfans)\b",
]
ABUSE_WORDS = {
    "fuck", "fucking", "shit", "bitch", "asshole", "bastard", "idiot", "stupid",
    "scam", "scammer", "fraud", "fake news", "bullshit", "moron", "retard",
    "chutiya", "madarchod", "bhenchod", "harami", "gandu", "kutta",
}


def redact(text: str, secrets: list[str] | None = None) -> str:
    cleaned = text or ""
    for s in secrets or []:
        if s and len(s) >= 8:
            cleaned = cleaned.replace(s, "[REDACTED]")
    cleaned = re.sub(r"EAA[A-Za-z0-9_-]{12,}", "EAA...[REDACTED]", cleaned)
    cleaned = re.sub(r"(access_token=)[^&\s\"']+", r"\1[REDACTED]", cleaned)
    return cleaned


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "replied": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("replied"), dict):
            data["replied"] = {}
        return data
    except Exception:
        return {"version": 1, "replied": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".replied_comments_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def is_spam_or_abusive(text: str) -> tuple[bool, str]:
    if not text or not text.strip():
        return True, "empty"
    low = text.lower().strip()
    for pat in SPAM_PATTERNS:
        if re.search(pat, low, flags=re.IGNORECASE):
            return True, "spam_pattern"
    words = set(re.findall(r"[a-z]+", low))
    if words & ABUSE_WORDS:
        return True, "abusive"
    return False, ""


def _pick(options: list[str], seed: str) -> str:
    idx = int(hashlib.sha256(seed.encode("utf-8")).hexdigest(), 16) % len(options)
    return options[idx]


def detect_intent(text: str) -> str:
    low = text.lower().strip()

    # Check if comment is asking a question
    if "?" in text or re.search(
        r"^(?:what|how|why|where|when|which|who|can|could|is|are|do|does|did|will)\b",
        low,
    ):
        return "question"

    # Guessing a number (very common on BlinkShift eye tests & PauseLock challenges)
    if re.fullmatch(r"\s*#?\d{1,2}\s*[!.]*\s*", low) or re.search(
        r"\b(?:guess|number|cube|orb|ball|crown|prism|tile|cup|box)\s*#?\d{1,2}\b", low
    ):
        return "number_guess"

    # Success / nailed it / first try
    if re.search(
        r"\b(?:first try|1st try|nailed it|got it|easy|too easy|yes+|yep|locked|100%|perfect|tracked it|found it)\b",
        low,
    ):
        return "success"

    # Missed / hard / fooled / failed / tries
    if re.search(
        r"\b(?:miss|missed|hard|impossible|fooled|lost it|failed|fail|wrong|tricky|couldn'?t|can'?t|\d+\s*tries)\b",
        low,
    ):
        return "challenge_miss"

    # Praise / positive reaction
    if re.search(
        r"\b(?:love|amazing|awesome|cool|nice|great|wow|beautiful|genius|brilliant|incredible|fire|best|good|super|fantastic|mind ?blown)\b",
        low,
    ):
        return "praise"

    # Nostalgia / emotional reaction (FlipSide Frames / Elena)
    if re.search(
        r"\b(?:childhood|memories|remember|cry|cried|heartbreaking|true|so true|facts|agree|real|deep|classic|miss those)\b",
        low,
    ):
        return "nostalgia_agree"

    # Short thank you / greeting
    if re.search(r"\b(?:thanks|thank you|thx|hi|hello|hey)\b", low):
        return "greeting"

    # Emoji-only comment
    if not re.search(r"[a-zA-Z0-9]", text):
        return "emoji"

    return "general"


PAGE_REPLY_BANK: dict[str, dict[str, list[str]]] = {
    "page1": {  # BlinkShift — eye tests & tracking challenges
        "number_guess": [
            "Solid guess! Did you keep your eyes locked all the way to the reveal? 👀🔥",
            "Love that call! Check the ending and let us know if you got it on the first try! 🎯",
            "Ooh, bold pick! Were your eyes faster than the shuffle this time? ✨",
        ],
        "success": [
            "Eagle eyes! Most people lose track halfway through — seriously impressive! 👀🏆",
            "First try club! Your focus is next level. Ready for the next challenge? 🔥",
            "Nailed it! You're officially in the top 1% of trackers. More coming soon! ✨",
        ],
        "challenge_miss": [
            "That shuffle gets almost everyone! Give it one more replay without blinking — you've got this! 😂👀",
            "Don't feel bad, this one was built to trick your brain! How close were you? 🔥",
            "Haha, it's tougher than it looks! Try tracking it again and drop your score! 🎯",
        ],
        "question": [
            "Great question! Rewatch the last few swaps closely and see if it pops out — we post fresh tracking tests every day! 👀",
            "Thanks for asking! Which exact swap threw you off? Let us know and we'll drop a harder one next! 🔥",
        ],
        "praise": [
            "Thank you! Glad you enjoyed the challenge — follow along for daily eye tests! 👀🔥",
            "Appreciate you! Stay tuned, the next tracking puzzle gets even wilder! ✨",
        ],
        "emoji": [
            "Those eyes were working overtime! 👀🔥 Drop your guess below!",
            "Love the energy! Did you track it without replaying? 🎯",
        ],
        "general": [
            "Thanks for playing along! Drop your guess before the reveal next time — we post new eye tests daily! 👀✨",
            "Appreciate the comment! How tough was this one from 1 to 10? 🔥",
        ],
    },
    "page2": {  # FlipSide Frames — nostalgia & story deep-dives
        "nostalgia_agree": [
            "It really hits differently when you look back at it as an adult, doesn't it? Thanks for sharing your thoughts! ✨",
            "So glad this one resonated with you! Those classic stories always carry a deeper message. 💭",
            "Right? Rewatching childhood favorites as an adult unlocks a whole new meaning. Thanks for being here! 🎬",
        ],
        "question": [
            "Such a great question! There are a few interesting theories behind that detail — what's your take on it? 💭",
            "Love that you're thinking deeper about it! What part of the story stood out most to you? ✨",
        ],
        "praise": [
            "Thank you so much! We love uncovering the hidden meaning behind classic stories — glad you enjoyed this one! 🎬✨",
            "Appreciate you watching! Which movie or story should we break down next? 💭",
        ],
        "emoji": [
            "Right in the feels! Thanks for watching — which classic story hits you the hardest? ✨",
            "Love seeing this! Drop your favorite throwback movie below! 🎬",
        ],
        "general": [
            "Thanks for sharing your perspective! What classic story or movie should we revisit next? 🎬💭",
            "Appreciate you joining the conversation! It's always fun seeing how everyone remembers these classics. ✨",
        ],
    },
    "page3": {  # PauseLock USA — reflex pause challenges
        "success": [
            "100% locked! Your reflexes are crazy fast! Drop your timing rating out of 10! 🏆🔥",
            "Boom — clean lock! Most people need 5+ tries for that one. Respect! 👊🏁",
            "Nailed it! Save this one to challenge your friends and see if they can beat you! 🔥",
        ],
        "challenge_miss": [
            "So close! This pause challenge humbles everyone on the first try. Give it another tap! 😂🔥",
            "Don't sweat it — timing the lock right on the mark takes serious reflexes. How many tries so far? 🏁",
            "Haha, it moves fast! Blink once and it's gone. Try again and let us know when you lock it! 🛻",
        ],
        "number_guess": [
            "Nice! Keep tapping until you nail the exact 100% lock! Drop how many tries it took! 🏁",
        ],
        "question": [
            "Good question! The trick is anticipating the frame right before it aligns — give it a try and let us know your score! 🔥",
            "Thanks for asking! Which ride do you want us to feature in the next pause challenge? 🏎️",
        ],
        "praise": [
            "Appreciate you! Follow for daily pause challenges and test your reflexes! 🔥🏁",
            "Thanks for watching! What truck or muscle car should we drop next? 🛻✨",
        ],
        "emoji": [
            "Reflexes tested! 🔥 How many tries did it take you?",
            "Love the hype! 🏁 Did you lock it on the first try?",
        ],
        "general": [
            "Thanks for dropping by! How many tries did it take to lock this one? 😂🏁",
            "Appreciate the comment! Tell us what vehicle we should do next! 🔥",
        ],
    },
    "page4": {  # Elena — DIY & upcycling transformations
        "praise": [
            "Thank you so much! It's amazing what a little creativity and patience can transform. ✨🛠️",
            "So glad you loved the transformation! Which upcycling project should I try next? 💚",
            "Thank you! Giving old forgotten pieces a second life is the best feeling. ✨",
        ],
        "question": [
            "Great question! Happy to share — patience, good prep work, and taking it step by step make the biggest difference. What are you thinking of making? 🛠️",
            "Thanks for asking! Every surface is a little different, so good cleaning and priming first really help it last. ✨",
        ],
        "emoji": [
            "Thank you so much for the love! ✨💚",
            "So glad you enjoyed this transformation! 🛠️",
        ],
        "general": [
            "Thanks so much for watching and commenting! Would you try this DIY at home? ✨🛠️",
            "Appreciate you being here! Let me know what old item you'd love to see transformed next! 💚",
        ],
    },
    "page5": {  # Que Doc — science & health facts
        "question": [
            "Great question! Daily habits make a big difference — always stick to verified science and check with a doctor for personal health advice. Thanks for asking! 🙌",
            "Really thoughtful question! Small precautions go a long way when it comes to everyday safety. Which topic should we cover next? 🧠✨",
        ],
        "praise": [
            "Thank you! Please share this with someone who should know about it — awareness saves lives! 🙌✨",
            "Glad this was helpful! Stay safe and let us know what everyday myth you want us to fact-check next. 🧠",
        ],
        "nostalgia_agree": [
            "So true! Most people don't realize how everyday habits can add up over time. Thanks for sharing! 🙌",
            "Agreed! Spreading awareness about the science behind daily routines really helps everyone stay safe. ✨",
        ],
        "emoji": [
            "Thanks for watching! Share this with family or friends who should see it! 🙌",
            "Appreciate the support! More everyday science facts coming soon. ✨",
        ],
        "general": [
            "Thank you for your comment! Let us know if there's an everyday health or science habit you'd like us to break down next. 🙌",
            "Appreciate you watching! Always good to stay informed — feel free to share this with someone who needs to hear it. ✨",
        ],
    },
    "page6": {
        "question": [
            "Great question! Every matchup comes down to power, speed, and instinct. Which wild battle should we drop next? 🔥",
            "Solid pick to ask about! Nature never plays fair — who do you think has the edge in a rematch? 👀",
        ],
        "praise": [
            "Glad that showdown hit hard! Follow for a brand-new wild battle every single day. 🔥",
            "Appreciate you watching! Which two predators or survivors do you want to see face off next? 🦁",
        ],
        "nostalgia_agree": [
            "100%! You can never count out the defender in the wild — one counterattack flips everything. 💪",
            "Facts! Raw instinct wins fights nobody expects. Drop tomorrow's matchup idea below! 🔥",
        ],
        "emoji": [
            "Appreciate the hype! Drop your pick for the next wild showdown! 🔥",
            "Thanks for watching! New animal battle dropping daily. 👀",
        ],
        "general": [
            "Love the energy! Who were you rooting for in this battle — drop your team below! 🔥",
            "Thanks for jumping in! Suggest our next wild face-off in the comments. 🦁",
        ],
    },
}

DEFAULT_REPLIES = {
    "question": [
        "Great question! Thanks for reaching out — we appreciate you watching! 🙌",
    ],
    "praise": [
        "Thank you so much for the support! Glad you enjoyed this! 🙌✨",
    ],
    "emoji": [
        "Thanks for the love! Appreciate you being here! ✨",
    ],
    "general": [
        "Thanks for commenting! We really appreciate you watching! 🙌",
    ],
}


def generate_english_reply(page_slot: str, comment_text: str, comment_id: str) -> str:
    intent = detect_intent(comment_text)
    bank = PAGE_REPLY_BANK.get(page_slot, DEFAULT_REPLIES)
    candidates = bank.get(intent) or bank.get("general") or DEFAULT_REPLIES["general"]
    return _pick(candidates, f"{page_slot}:{comment_id}:{intent}")


def parse_created_time(iso_str: str | None) -> float:
    if not iso_str:
        return 0.0
    try:
        return datetime.fromisoformat(iso_str.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


def api_request(
    session: Any,
    method: str,
    url: str,
    params: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
    secrets: list[str] | None = None,
    timeout: int = 30,
) -> tuple[dict[str, Any] | None, int | None, str | None]:
    try:
        if method == "GET":
            resp = session.get(url, params=params, timeout=timeout)
        else:
            resp = session.post(url, params=params, data=data, timeout=timeout)
        body = resp.json() if resp.content else {}
        if resp.status_code >= 400 or (isinstance(body, dict) and "error" in body):
            err = body.get("error", {}) if isinstance(body, dict) else {}
            code = err.get("code")
            subcode = err.get("error_subcode")
            msg = redact(str(err.get("message") or resp.text), secrets)
            sub_txt = f", subcode={subcode}" if subcode is not None else ""
            return None, code, f"HTTP {resp.status_code} (code={code}{sub_txt}): {msg}"
        return body, None, None
    except Exception as exc:
        return None, None, redact(str(exc), secrets)


def _stop_scope(code: int | None, subcode: int | None = None, message: str = "") -> str:
    """Return 'global' (368), 'deleted' (page removed/inaccessible), 'page' (190), else ''."""
    if code == 368:
        return "global"
    if page_cleanup.is_page_deleted_or_inaccessible(code, subcode, message):
        return "deleted"
    if code == 190:
        return "page"
    return ""


def _parse_subcode(err_text: str | None) -> int | None:
    if not err_text:
        return None
    m = re.search(r"subcode=(\d+)", err_text)
    return int(m.group(1)) if m else None


def _purge_deleted_page_in_agent(
    page: dict[str, Any],
    state: dict[str, Any],
    state_path: Path,
    scheduled_entries: list[dict[str, Any]],
    dry_run: bool,
    reason: str,
) -> None:
    slot = str(page.get("slot") or "").strip()
    page_name = str(page.get("name") or slot).strip()
    page_id = os.environ.get(str(page.get("page_id_env") or ""), "").strip() or str(page.get("page_id") or "").strip()
    print(f"  [DELETED-PAGE] {slot}: {page_name} — stopping comments/first-comments ({reason}).")
    if dry_run:
        return
    slots = {slot} if slot else set()
    page_ids = {page_id} if page_id else set()
    rep_n, fc_n = page_cleanup.purge_pages_from_replied_log_data(state, slots, page_ids)
    if rep_n or fc_n:
        save_state(state_path, state)
    # Remove from in-memory scheduled_entries too
    scheduled_entries[:] = [
        e
        for e in scheduled_entries
        if not (
            isinstance(e, dict)
            and (
                (str(e.get("page_slot") or "").strip() in slots)
                or (str(e.get("page_id") or "").strip() in page_ids)
            )
        )
    ]
    is_default_state = state_path == DEFAULT_STATE_PATH
    counts = page_cleanup.purge_deleted_pages_data(
        [{"slot": slot, "page_id": page_id}],
        scheduled_log_path=SCHEDULED_LOG_PATH if is_default_state else None,
        replied_log_path=None,  # Already updated & saved atomically from in-memory state
        stats_history_path=page_cleanup.DEFAULT_STATS_HISTORY if is_default_state else None,
        page_stats_path=page_cleanup.DEFAULT_PAGE_STATS if is_default_state else None,
    )
    print(
        f"  [PURGED] {slot}: replied={rep_n}, first_comments={fc_n}, "
        f"scheduled={counts['scheduled_removed']}, history={counts['history_entries_removed']}, "
        f"page_stats={counts['page_stats_removed']}"
    )


def process_page(
    session: Any,
    base: str,
    page: dict[str, Any],
    state: dict[str, Any],
    all_secrets: list[str],
    dry_run: bool,
    lookback_hours: int,
    max_replies: int,
    max_posts: int,
) -> tuple[int, int, int, str]:
    """Process comments for one Page. Returns (replied, skipped, errors, stop_scope)."""
    slot = page["slot"]
    page_name = page.get("name", slot)
    if not page.get("enabled", True):
        print(f"=== {slot}: {page_name} — SKIPPED (disabled in config) ===")
        return 0, 0, 0, ""

    page_id = os.environ.get(page["page_id_env"], "").strip() or page.get("page_id", "")
    token = os.environ.get(page["token_env"], "").strip()

    if not page_id or not token:
        print(f"=== {slot}: {page_name} — SKIPPED (missing env credentials) ===")
        return 0, 0, 0, ""

    print(f"=== {slot}: {page_name} (dry_run={dry_run}) ===")
    cutoff_ts = time.time() - (lookback_hours * 3600)
    replied_map: dict[str, Any] = state["replied"]

    # Fetch recent published videos/Reels AND published_posts to catch all comments
    media_ids: list[tuple[str, str]] = []
    seen_ids: set[str] = set()

    videos, code, err = api_request(
        session,
        "GET",
        f"{base}/{page_id}/videos",
        params={
            "fields": "id,title,created_time,published,comments.summary(true).limit(0)",
            "limit": max_posts,
            "access_token": token,
        },
        secrets=all_secrets,
    )
    if err:
        print(f"  [ERR] videos fetch failed: {err}")
        scope = _stop_scope(code, _parse_subcode(err), err)
        if scope:
            return 0, 0, (0 if scope == "deleted" else 1), scope
    else:
        for v in (videos or {}).get("data", []):
            if not v.get("published", True):
                continue
            vid_id = v.get("id")
            c_count = int(((v.get("comments") or {}).get("summary") or {}).get("total_count") or 0)
            if vid_id and c_count > 0 and vid_id not in seen_ids:
                seen_ids.add(vid_id)
                media_ids.append((vid_id, "video"))

    posts, code, err = api_request(
        session,
        "GET",
        f"{base}/{page_id}/published_posts",
        params={
            "fields": "id,created_time,comments.summary(true).limit(0)",
            "limit": max_posts,
            "access_token": token,
        },
        secrets=all_secrets,
    )
    if err:
        print(f"  [ERR] published_posts fetch failed: {err}")
        scope = _stop_scope(code, _parse_subcode(err), err)
        if scope:
            return 0, 0, (0 if scope == "deleted" else 1), scope
    else:
        for pt in (posts or {}).get("data", []):
            pt_id = pt.get("id")
            c_count = int(((pt.get("comments") or {}).get("summary") or {}).get("total_count") or 0)
            if pt_id and c_count > 0 and pt_id not in seen_ids:
                seen_ids.add(pt_id)
                media_ids.append((pt_id, "post"))

    if not media_ids:
        print("  No posts/Reels with comments found.")
        return 0, 0, 0, ""

    print(f"  Checking {len(media_ids)} post(s)/Reel(s) with comments...")
    replied = 0
    skipped = 0
    errors = 0
    seen_comments: set[str] = set()

    for obj_id, obj_kind in media_ids:
        if replied >= max_replies:
            print(f"  Reached max_replies={max_replies} for {slot}; pausing until next run.")
            break

        comments_resp, code, err = api_request(
            session,
            "GET",
            f"{base}/{obj_id}/comments",
            params={
                "fields": "id,message,from{id,name},created_time,comments.limit(10){id,from{id}}",
                "filter": "toplevel",
                "limit": 50,
                "access_token": token,
            },
            secrets=all_secrets,
        )
        if err:
            print(f"  [WARN] comments fetch failed on {obj_kind} {obj_id}: {err}")
            scope = _stop_scope(code, _parse_subcode(err), err)
            if scope:
                return replied, skipped, (errors if scope == "deleted" else errors + 1), scope
            errors += 1
            continue

        for c in (comments_resp or {}).get("data", []):
            if replied >= max_replies:
                break
            cid = c.get("id") or ""
            if not cid or cid in seen_comments:
                continue
            seen_comments.add(cid)

            if cid in replied_map:
                skipped += 1
                continue

            author = c.get("from") or {}
            author_id = str(author.get("id") or "")
            if author_id == page_id:
                skipped += 1
                continue

            created_ts = parse_created_time(c.get("created_time"))
            if created_ts and created_ts < cutoff_ts:
                skipped += 1
                continue

            # Check if the Page already replied on Facebook directly
            sub_comments = ((c.get("comments") or {}).get("data")) or []
            if any(str((sc.get("from") or {}).get("id") or "") == page_id for sc in sub_comments):
                replied_map[cid] = {
                    "page_slot": slot,
                    "source": "existing_fb_reply",
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }
                skipped += 1
                continue

            msg_text = (c.get("message") or "").strip()
            blocked, reason = is_spam_or_abusive(msg_text)
            if blocked:
                print(f"  [SKIP:{reason}] comment={cid}")
                replied_map[cid] = {
                    "page_slot": slot,
                    "source": f"skipped_{reason}",
                    "recorded_at": datetime.now(timezone.utc).isoformat(),
                }
                skipped += 1
                continue

            reply_text = generate_english_reply(slot, msg_text, cid)
            preview_in = msg_text.replace("\n", " ")[:60]

            if dry_run:
                print(f"  [DRY-RUN] {obj_kind}={obj_id} comment={cid} | \"{preview_in}\" -> \"{reply_text}\"")
                replied += 1
                continue

            _, r_code, r_err = api_request(
                session,
                "POST",
                f"{base}/{cid}/comments",
                data={"message": reply_text, "access_token": token},
                secrets=all_secrets,
            )
            if r_err:
                print(f"  [ERR] reply failed on comment={cid}: {r_err}")
                errors += 1
                scope = _stop_scope(r_code, _parse_subcode(r_err), r_err)
                if scope:
                    return replied, skipped, (errors - 1 if scope == "deleted" else errors), scope
                continue

            print(f"  [REPLIED] comment={cid} | \"{preview_in}\" -> \"{reply_text}\"")
            replied_map[cid] = {
                "page_slot": slot,
                "object_id": obj_id,
                "reply": reply_text,
                "replied_at": datetime.now(timezone.utc).isoformat(),
            }
            replied += 1
            time.sleep(1.5)  # Gentle pacing between replies

    return replied, skipped, errors, ""


def post_first_comments_for_page(
    session: Any,
    base: str,
    page: dict[str, Any],
    state: dict[str, Any],
    scheduled_entries: list[dict[str, Any]],
    all_secrets: list[str],
    dry_run: bool,
    max_first_comments: int = 10,
) -> tuple[int, int, str]:
    """Post each newly published video's pinned_comment as the Page's first engagement comment."""
    slot = page["slot"]
    if not page.get("enabled", True):
        return 0, 0, ""

    page_id = os.environ.get(page["page_id_env"], "").strip() or page.get("page_id", "")
    token = os.environ.get(page["token_env"], "").strip()
    if not page_id or not token:
        return 0, 0, ""

    first_map = state.setdefault("first_comments", {})
    now_ts = time.time()
    posted = 0
    errors = 0

    for entry in scheduled_entries:
        if posted >= max_first_comments:
            break
        if entry.get("page_slot") != slot:
            continue
        vid_id = str(entry.get("fb_video_id") or "").strip()
        comment_text = (entry.get("pinned_comment") or "").replace("**", "").strip()
        sched_ts = float(entry.get("scheduled_publish_time") or 0)
        if not vid_id or not comment_text or vid_id in first_map:
            continue
        # Only attempt once the scheduled publish time has passed (with a 2-min buffer)
        if sched_ts and sched_ts > now_ts - 120:
            continue

        # Verify on Facebook that the video is actually published & Page hasn't commented yet
        vid_info, code, err = api_request(
            session,
            "GET",
            f"{base}/{vid_id}",
            params={
                "fields": "id,published,comments.limit(10){id,from{id}}",
                "access_token": token,
            },
            secrets=all_secrets,
        )
        if err:
            scope = _stop_scope(code, _parse_subcode(err), err)
            if scope:
                print(f"  [ERR] first-comment check failed on {slot} video={vid_id}: {err}")
                return posted, (errors if scope == "deleted" else errors + 1), scope
            continue
        if not (vid_info or {}).get("published", False):
            continue

        existing_comments = ((vid_info or {}).get("comments") or {}).get("data") or []
        if any(str((ec.get("from") or {}).get("id") or "") == page_id for ec in existing_comments):
            first_map[vid_id] = {
                "page_slot": slot,
                "source": "existing_page_comment",
                "recorded_at": datetime.now(timezone.utc).isoformat(),
            }
            continue

        if dry_run:
            print(f"  [DRY-RUN:FIRST-COMMENT] video={vid_id} -> \"{comment_text[:70]}\"")
            posted += 1
            continue

        _, p_code, p_err = api_request(
            session,
            "POST",
            f"{base}/{vid_id}/comments",
            data={"message": comment_text, "access_token": token},
            secrets=all_secrets,
        )
        if p_err:
            print(f"  [ERR] first comment failed on video={vid_id}: {p_err}")
            errors += 1
            scope = _stop_scope(p_code, _parse_subcode(p_err), p_err)
            if scope:
                return posted, (errors - 1 if scope == "deleted" else errors), scope
            continue

        print(f"  [FIRST-COMMENT] video={vid_id} -> \"{comment_text[:70]}\"")
        first_map[vid_id] = {
            "page_slot": slot,
            "posted_at": datetime.now(timezone.utc).isoformat(),
            "comment_preview": comment_text[:120],
        }
        posted += 1
        time.sleep(1.5)

    return posted, errors, ""


def main() -> int:
    parser = argparse.ArgumentParser(description="Automated English Facebook Comment Reply Agent")
    parser.add_argument("--dry-run", action="store_true", help="Preview replies without posting")
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH, help="State file path")
    parser.add_argument("--lookback-hours", type=int, default=DEFAULT_LOOKBACK_HOURS)
    parser.add_argument("--max-replies-per-page", type=int, default=DEFAULT_MAX_REPLIES_PER_PAGE)
    parser.add_argument("--max-posts-per-page", type=int, default=DEFAULT_MAX_POSTS_PER_PAGE)
    args = parser.parse_args()

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    version = os.environ.get("GRAPH_API_VERSION") or cfg.get("graph_api_version") or "v27.0"
    base = f"https://graph.facebook.com/{version}"
    pages = cfg.get("pages", [])

    scheduled_entries: list[dict[str, Any]] = []
    if SCHEDULED_LOG_PATH.exists():
        try:
            scheduled_entries = json.loads(SCHEDULED_LOG_PATH.read_text(encoding="utf-8")).get("scheduled", [])
        except Exception:
            scheduled_entries = []

    all_secrets = [os.environ.get(p["token_env"], "").strip() for p in pages]
    all_secrets.append(os.environ.get("META_APP_SECRET", "").strip())
    user_token = os.environ.get("FB_USER_TOKEN", "").strip()
    if user_token:
        all_secrets.append(user_token)

    import requests

    state = load_state(args.state)
    session = requests.Session()

    live_page_ids: set[str] | None = None
    live_page_tokens: dict[str, str] = {}
    if user_token:
        next_url: str | None = f"{base}/me/accounts"
        next_params: dict[str, Any] | None = {
            "fields": "id,access_token",
            "limit": 100,
            "access_token": user_token,
        }
        disc_err: str | None = None
        found_ids: set[str] = set()
        for _ in range(10):
            if not next_url:
                break
            body, _, err = api_request(session, "GET", next_url, params=next_params or {}, secrets=all_secrets)
            if err:
                disc_err = err
                break
            for row in ((body or {}).get("data") or []):
                if isinstance(row, dict):
                    pid = str(row.get("id") or "").strip()
                    if pid:
                        found_ids.add(pid)
                        ptok = str(row.get("access_token") or "").strip()
                        if ptok:
                            live_page_tokens[pid] = ptok
                            all_secrets.append(ptok)
            nxt = ((body or {}).get("paging") or {}).get("next") if isinstance(body, dict) else None
            next_url = str(nxt) if nxt else None
            next_params = None
        if disc_err:
            print(f"[warn] /me/accounts check failed in comment agent (continuing with per-Page checks): {disc_err}")
        else:
            live_page_ids = found_ids
            print(f"[DISCOVERY] /me/accounts ok: {len(live_page_ids)} live Page(s).")

    now_ist = datetime.now(timezone.utc).astimezone(IST).strftime("%Y-%m-%d %H:%M IST")
    print(f"# Facebook Auto Comment Reply Agent ({now_ist})")
    print(f"Graph API: {version} | dry_run={args.dry_run} | lookback={args.lookback_hours}h\n")

    total_replied = 0
    total_skipped = 0
    total_first_comments = 0
    total_errors = 0
    total_removed = 0

    for page in pages:
        slot = str(page.get("slot") or "").strip()
        if not page.get("enabled", True):
            print(f"=== {slot}: {page.get('name', slot)} — SKIPPED (disabled in config) ===")
            continue
        page_id = os.environ.get(str(page.get("page_id_env") or ""), "").strip() or str(page.get("page_id") or "").strip()
        token_env = str(page.get("token_env") or "")
        token = os.environ.get(token_env, "").strip()
        if not token and page_id and page_id in live_page_tokens:
            token = live_page_tokens[page_id]
            os.environ[token_env] = token
            print(f"[auth] Resolved live Page token in-memory for {slot} ({page.get('name', slot)}) via /me/accounts.")

        if live_page_ids is not None and page_id and page_id not in live_page_ids:
            _purge_deleted_page_in_agent(
                page, state, args.state, scheduled_entries, args.dry_run,
                reason="not returned by /me/accounts",
            )
            total_removed += 1
            continue

        if page_id and token:
            _, p_code, p_err = api_request(
                session,
                "GET",
                f"{base}/{page_id}",
                params={"fields": "id,name", "access_token": token},
                secrets=all_secrets,
            )
            if p_err:
                scope = _stop_scope(p_code, _parse_subcode(p_err), p_err)
                if scope == "deleted":
                    _purge_deleted_page_in_agent(
                        page, state, args.state, scheduled_entries, args.dry_run,
                        reason=p_err,
                    )
                    total_removed += 1
                    continue
                if scope == "global":
                    print(f"[STOP] Halting due to Meta policy block (code 368) on {slot}: {p_err}")
                    total_errors += 1
                    break
                if scope == "page":
                    print(f"[SKIP-PAGE] Skipping {slot} after token/role error (code 190): {p_err}")
                    total_errors += 1
                    continue

        fc_posted, fc_errors, fc_stop = post_first_comments_for_page(
            session=session,
            base=base,
            page=page,
            state=state,
            scheduled_entries=scheduled_entries,
            all_secrets=all_secrets,
            dry_run=args.dry_run,
        )
        total_first_comments += fc_posted
        total_errors += fc_errors
        if not args.dry_run:
            save_state(args.state, state)
        if fc_stop == "global":
            print("[STOP] Halting due to Meta policy block (code 368) during first-comment publishing.")
            break
        if fc_stop == "deleted":
            _purge_deleted_page_in_agent(
                page, state, args.state, scheduled_entries, args.dry_run,
                reason="Page deleted/inaccessible during first-comment check",
            )
            total_removed += 1
            continue
        if fc_stop == "page":
            print(f"[SKIP-PAGE] Skipping {page['slot']} after token/role error (code 190); continuing with remaining Pages.")
            continue

        replied, skipped, errors, stop_scope = process_page(
            session=session,
            base=base,
            page=page,
            state=state,
            all_secrets=all_secrets,
            dry_run=args.dry_run,
            lookback_hours=args.lookback_hours,
            max_replies=args.max_replies_per_page,
            max_posts=args.max_posts_per_page,
        )
        total_replied += replied
        total_skipped += skipped
        total_errors += errors
        if not args.dry_run:
            save_state(args.state, state)
        if stop_scope == "global":
            print("[STOP] Halting due to Meta policy block (code 368).")
            break
        if stop_scope == "deleted":
            _purge_deleted_page_in_agent(
                page, state, args.state, scheduled_entries, args.dry_run,
                reason="Page deleted/inaccessible during comment sync",
            )
            total_removed += 1
            continue
        if stop_scope == "page":
            print(f"[SKIP-PAGE] {page['slot']} hit token/role error (code 190); continuing with remaining Pages.")
            continue

    print(
        f"\nSummary: first_comments={total_first_comments}, replied={total_replied}, skipped={total_skipped}, "
        f"removed_pages={total_removed}, errors={total_errors}, dry_run={args.dry_run}"
    )
    return 1 if total_errors > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
