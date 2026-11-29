#!/usr/bin/env python3
"""Schedule and publish blog posts to social channels.

Why this exists rather than a Postiz login: Postiz is a full scheduling suite
(Postgres, Redis, Temporal, a Next.js UI) — the right tool for a team running
ten channels, and far too much machinery for one blog feeding three Telegram
channels. What we actually need is (a) a calendar the owner can read, (b) an
idempotent sender that never posts twice, and (c) an adapter so the same plan can
be handed to Postiz later without rewriting anything.

The three subcommands:

    --calendar          print the schedule: post, time, channel, status
    --due               send everything whose time has come (idempotent)
    --dry-run           print the exact payloads, send nothing

Design rules that matter more than the code:

1. **A Telegram bot can post to a channel with `sendMessage` alone.** Postiz's
   Telegram provider connects by long-polling `getUpdates`, and Telegram allows
   one process per bot token — so a Postiz instance sharing the Hermes gateway's
   bot token would fight it for updates (`409 Conflict`). Outbound publishing
   needs none of that, which is why this script can use a bot that is also doing
   something else.
2. **Never post a URL that does not resolve.** Every send first checks the live
   page returns 200. A social post pointing at a 404 is worse than a late post.
3. **Idempotency lives in a ledger, not in hope.** Each (slug, lang, channel,
   text) has one key; a second run sends nothing. A cron every 15 minutes is
   then safe.
4. **The message is derived, not hand-written.** Title + excerpt + link, so a
   retitled post sends the new title. `social_text` in the front matter
   overrides it when a post deserves bespoke copy.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import os
import pathlib
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
CMS = {"en": ROOT / "cms/blog", "ru": ROOT / "cms/blog-ru", "fr": ROOT / "cms/blog-fr"}
LEDGER = pathlib.Path.home() / ".hermes/state/social_ledger.json"
SITE = "https://visa2.au"
TZ = "Australia/Sydney"
# Social goes out a few minutes after the page is live, so the link resolves.
DELAY_MINUTES = 10

# Go-live for social. Everything older is the back catalogue: it must never be
# sent by a first cron run, or day one posts sixteen articles in three languages.
SOCIAL_SINCE = dt.datetime(2026, 11, 28, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=11)))

# Only ONE Telegram channel exists: @visa2au, and it is the RUSSIAN channel
# (601 subscribers, "Visa2.au: Австралия — переезды и иммиграция"). Verified
# 2026-11-30: @visa2au_ru, @visa2au_en and @visa2au_fr are unregistered
# usernames, so mapping en/fr to them would either 400 on a dead username or,
# worse, address English copy at the Russian channel. A language with no channel
# entry is therefore skipped rather than guessed at.
CHANNELS = {
    "ru": os.environ.get("TG_CHANNEL_RU", "@visa2au"),
}
# Point at a mock in tests: TELEGRAM_API_BASE=http://127.0.0.1:8899
TG_API = os.environ.get("TELEGRAM_API_BASE", "https://api.telegram.org")
TG_TOKEN_FILE = pathlib.Path.home() / ".hermes/secrets/telegram_publisher_token"
POSTIZ_BASE = os.environ.get("POSTIZ_BASE", "https://postiz.visa2.au")
POSTIZ_KEY_FILE = pathlib.Path.home() / ".hermes/secrets/postiz_api_key"


# ─────────────────────────────── front matter ───────────────────────────────

def _front_matter(path: pathlib.Path) -> dict:
    """Minimal YAML for the flat keys and the one nested `social:` block."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.index("\n---", 4)
    fm: dict = {}
    nested: dict | None = None
    for line in text[4:end].splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s+\w", line) and nested is not None:
            k, _, v = line.strip().partition(":")
            nested[k.strip()] = v.strip().strip('"').strip("'")
            continue
        k, _, v = line.partition(":")
        k, v = k.strip(), v.strip()
        if v == "" and k in ("social",):
            nested = {}
            fm[k] = nested
            continue
        nested = None
        if v in ("true", "false"):
            fm[k] = v == "true"
        else:
            fm[k] = v.strip('"').strip("'")
    return fm


def posts() -> list[dict]:
    out = []
    for lang, folder in CMS.items():
        if not folder.exists():
            continue
        for path in sorted(folder.glob("*.md")):
            fm = _front_matter(path)
            if not fm.get("slug"):
                continue
            out.append({"lang": lang, "slug": fm["slug"], "fm": fm, "path": path})
    return out


# ─────────────────────────────────── plan ───────────────────────────────────

def _parse_when(p: dict) -> dt.datetime | None:
    """publish_at wins; otherwise the post's date at 09:00 Sydney, + DELAY_MINUTES."""
    fm = p["fm"]
    raw = fm.get("publish_at") or fm.get("date")
    if not raw:
        return None
    try:
        if len(raw) > 10:  # full timestamp with offset
            when = dt.datetime.fromisoformat(raw)
            if when.tzinfo is None:
                when = when.replace(tzinfo=dt.timezone(dt.timedelta(hours=11)))
        else:  # date only
            d = dt.date.fromisoformat(raw)
            when = dt.datetime(d.year, d.month, d.day, 9, 0,
                               tzinfo=dt.timezone(dt.timedelta(hours=11)))
    except ValueError:
        return None
    return when + dt.timedelta(minutes=DELAY_MINUTES)


def url_for(p: dict) -> str:
    prefix = {"en": "", "ru": "ru/", "fr": "fr/"}[p["lang"]]
    return f"{SITE}/{prefix}blog/{p['slug']}"


def message_for(p: dict) -> str:
    """Bespoke copy if the post has it; otherwise title + excerpt + link."""
    fm = p["fm"]
    if (fm.get("social") or {}).get("text"):
        return fm["social"]["text"].replace("{url}", url_for(p))
    title = html.escape(fm.get("title", p["slug"]))
    excerpt = html.escape(fm.get("excerpt") or fm.get("description") or "")
    if len(excerpt) > 380:
        excerpt = excerpt[:377].rstrip() + "…"
    parts = [f"<b>{title}</b>"]
    if excerpt:
        parts.append(excerpt)
    parts.append(url_for(p))
    return "\n\n".join(parts)


def calendar(now: dt.datetime | None = None) -> list[dict]:
    now = now or dt.datetime.now(dt.timezone.utc)
    ledger = load_ledger()
    rows = []
    for p in posts():
        when = _parse_when(p)
        channel = CHANNELS.get(p["lang"])
        text = message_for(p)
        if channel is None:
            # No channel for this language: it must never be sent, and it must not
            # borrow another language's channel either.
            rows.append({"post": p, "when": when, "channel": None, "text": text,
                         "key": None, "state": "no-channel"})
            continue
        key = key_for(p, channel, text)
        if when is None:
            state = "no-date"
        elif key in ledger.get("sent", {}):
            state = "sent"
        elif when < SOCIAL_SINCE:
            state = "backlog"     # pre-go-live, never auto-sent
        elif when <= now:
            state = "due"
        else:
            state = "scheduled"
        rows.append({"post": p, "when": when, "channel": channel, "text": text,
                     "key": key, "state": state})
    rows.sort(key=lambda r: (r["when"] or dt.datetime.max.replace(tzinfo=dt.timezone.utc)))
    return rows


# ────────────────────────────────── ledger ──────────────────────────────────

def key_for(p: dict, channel: str, text: str) -> str:
    raw = f"{p['slug']}|{p['lang']}|{channel}|{hashlib.sha256(text.encode()).hexdigest()[:16]}"
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def load_ledger() -> dict:
    if LEDGER.exists():
        try:
            return json.loads(LEDGER.read_text())
        except Exception:
            pass
    return {"sent": {}}


def save_ledger(ledger: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    tmp = LEDGER.with_suffix(".tmp")
    tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True) + "\n")
    os.chmod(tmp, 0o600)
    os.replace(tmp, LEDGER)


# ────────────────────────────── live-URL check ──────────────────────────────

def url_is_live(url: str, timeout: int = 20) -> tuple[bool, str]:
    req = urllib.request.Request(url, method="HEAD",
                                 headers={"User-Agent": "visa2au-social/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return (r.status == 200, f"HTTP {r.status}")
    except urllib.error.HTTPError as e:
        return (False, f"HTTP {e.code}")
    except Exception as e:
        return (False, f"{type(e).__name__}: {e}")


# ──────────────────────────────── telegram ─────────────────────────────────

def tg_token() -> str | None:
    if not TG_TOKEN_FILE.exists():
        return None
    value = TG_TOKEN_FILE.read_text().strip()
    return value or None


def tg_send(token: str, chat: str, text: str, photo: str | None = None) -> dict:
    """sendPhoto with the text as caption, or sendMessage. HTML parse mode."""
    if photo:
        payload = {"chat_id": chat, "photo": photo, "caption": text,
                   "parse_mode": "HTML"}
        method = "sendPhoto"
    else:
        payload = {"chat_id": chat, "text": text, "parse_mode": "HTML",
                   "link_preview_options": json.dumps({"is_disabled": False,
                                                       "prefer_large_media": True})}
        method = "sendMessage"
    data = urllib.parse.urlencode(payload).encode()
    req = urllib.request.Request(f"{TG_API}/bot{token}/{method}", data=data)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


# ───────────────────────────────── postiz ──────────────────────────────────

def postiz_post(text: str, when: dt.datetime, integration_ids: list[str]) -> dict:
    """Schedule through the Postiz public API (identical shape on Cloud and
    self-host). Kept thin: the plan is ours, Postiz only carries it out."""
    key = POSTIZ_KEY_FILE.read_text().strip()
    body = {
        "type": "schedule",
        "date": when.astimezone(dt.timezone.utc).isoformat().replace("+00:00", "Z"),
        "shortLink": False,
        "posts": [{"integration": {"id": i}, "value": [{"content": text}],
                    "settings": {}} for i in integration_ids],
    }
    req = urllib.request.Request(
        f"{POSTIZ_BASE}/public/v1/posts", data=json.dumps(body).encode(),
        headers={"Authorization": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


# ───────────────────────────────── dispatch ────────────────────────────────

def cmd_calendar(now: dt.datetime | None) -> int:
    rows = calendar(now)
    if not rows:
        print("no posts found in cms/")
        return 1
    print(f"{'when (Sydney)':22} {'lang':4} {'state':10} channel        post")
    for r in rows:
        when = (r["when"].astimezone(dt.timezone(dt.timedelta(hours=11))).strftime("%Y-%m-%d %H:%M")
                if r["when"] else "—")
        print(f"{when:22} {r['post']['lang']:4} {r['state']:10} {(r['channel'] or '—'):15} {r['post']['slug']}")
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    print("\n" + " · ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    return 0


def cmd_due(args, now: dt.datetime) -> int:
    rows = [r for r in calendar(now) if r["state"] == "due"]
    if getattr(args, "lang", None):
        rows = [r for r in rows if r["post"]["lang"] in args.lang]
        if not rows:
            print(f"nothing due for {'/'.join(args.lang)}")
            return 0
    if not rows:
        print("nothing due")
        return 0
    token = tg_token()
    if args.provider == "telegram" and not token and not args.dry_run:
        print("telegram: no token at ~/.hermes/secrets/telegram_publisher_token — "
              "nothing sent. Create the bot with @BotFather, add it to the channel "
              "as an administrator, and store the token there.")
        return 2

    ledger = load_ledger()
    sent = 0
    for r in rows[: args.limit]:
        url = url_for(r["post"])
        skip = args.dry_run or getattr(args, "skip_url_check", False)
        ok, why = (True, "check skipped") if skip else url_is_live(url)
        if not ok:
            print(f"  hold {r['post']['slug']} ({r['post']['lang']}): page not live ({why})")
            continue
        if args.dry_run:
            print(f"--- would send to {r['channel']} ({r['post']['lang']}) ---")
            print(r["text"])
            print()
            sent += 1
            continue
        try:
            if args.provider == "postiz":
                ids = args.integration or []
                if not ids:
                    print("  postiz: pass --integration <id> (from /public/v1/integrations)")
                    return 2
                res = postiz_post(r["text"], r["when"], ids)
                print(f"  postiz queued {r['post']['slug']} → {res}")
            else:
                photo = None
                if (r["post"]["fm"].get("social") or {}).get("photo", "true") == "true":
                    img = (r["post"]["fm"].get("image") or "").lstrip("/")
                    # sendPhoto fails the whole message if Telegram cannot fetch
                    # the file, so only attach an image that is really in the repo
                    if img and (ROOT / "app" / img).is_file():
                        photo = f"{SITE}/{img}"
                    elif img:
                        print(f"  note {r['post']['slug']}: {img} not in app/ — sending text only")
                res = tg_send(token or "", r["channel"], r["text"], photo)
                if not res.get("ok"):
                    print(f"  telegram refused {r['post']['slug']}: {res}")
                    continue
                mid = (res.get("result") or {}).get("message_id")
                print(f"  sent {r['post']['slug']} → {r['channel']} (message {mid})")
            ledger.setdefault("sent", {})[r["key"]] = {
                "slug": r["post"]["slug"], "lang": r["post"]["lang"],
                "channel": r["channel"], "provider": args.provider,
                "at": dt.datetime.now(dt.timezone.utc).isoformat(),
            }
            save_ledger(ledger)
            sent += 1
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            print(f"  failed {r['post']['slug']}: HTTP {e.code} {body}")
        except Exception as e:
            print(f"  failed {r['post']['slug']}: {type(e).__name__}: {e}")
    print(f"\n{sent} sent")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--calendar", action="store_true", help="print the schedule and exit")
    ap.add_argument("--due", action="store_true", help="send everything due now")
    ap.add_argument("--dry-run", action="store_true", help="print payloads, send nothing")
    ap.add_argument("--provider", choices=["telegram", "postiz"], default="telegram")
    ap.add_argument("--integration", action="append", help="Postiz integration id (repeatable)")
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--lang", action="append", choices=sorted(CMS),
                    help="restrict to these languages (repeatable). Languages with no "
                         "channel are skipped anyway; this is the belt to that braces.")
    ap.add_argument("--now", help="ISO timestamp to treat as now (for testing)")
    ap.add_argument("--skip-url-check", action="store_true",
                    help="send even if the live URL does not return 200 (staging)")
    args = ap.parse_args()

    now = (dt.datetime.fromisoformat(args.now) if args.now
           else dt.datetime.now(dt.timezone.utc))
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)

    if args.calendar:
        return cmd_calendar(now)
    if args.due:
        return cmd_due(args, now)
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
