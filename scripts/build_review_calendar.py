#!/usr/bin/env python3
"""Build a local review page: the publication calendar plus the unpublished drafts.

Hermes is a poor place to review a month of publishing — a chat log has no grid,
no drafts side by side, no sense of what is already live. This writes one
self-contained HTML file (no server, no external assets) that opens in the browser:

    python3 scripts/build_review_calendar.py

Output: ~/Documents/Visa2AU review/calendar.html — deliberately outside the repo,
because Cloudflare Pages serves the repository and a review page must never be
public.
"""
from __future__ import annotations

import datetime as dt
import html
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import social_publish as sp  # noqa: E402

OUT = pathlib.Path.home() / "Documents/Visa2AU review/calendar.html"
DRAFTS = ROOT / "cms/_drafts"
AEDT = dt.timezone(dt.timedelta(hours=11))
MONTHS = 4

STATE_STYLE = {
    "due":       ("#f0a000", "#3a2a00"),
    "scheduled": ("#1a2744", "#fbf6ed"),
    "sent":      ("#12704a", "#eafaf1"),
    "backlog":   ("#8b8f98", "#f2f2f4"),
    "no-date":   ("#c1622b", "#fdf0e8"),
}

CSS = """
:root{--navy:#1a2744;--cream:#fbf6ed;--amber:#f0a000;--ink:#12161f;--muted:#6c7380;--line:#e3dccd}
*{box-sizing:border-box}
body{margin:0;font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;
     color:var(--ink);background:var(--cream)}
header{padding:28px 32px 18px;border-bottom:1px solid var(--line)}
h1{margin:0 0 4px;font-size:22px;letter-spacing:-.2px}
h2{margin:30px 32px 10px;font-size:15px;text-transform:uppercase;letter-spacing:.08em;color:var(--muted)}
.sub{color:var(--muted);font-size:13px}
.counts{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}
.pill{font-size:12px;padding:4px 10px;border-radius:999px;border:1px solid var(--line);background:#fff}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:14px;margin:0 32px}
.month{border:1px solid var(--line);border-radius:12px;background:#fff;overflow:hidden}
.month h3{margin:0;padding:9px 12px;font-size:13px;background:var(--navy);color:#fff;font-weight:600}
.days{display:grid;grid-template-columns:repeat(7,1fr);gap:1px;background:var(--line);padding:1px}
.day{background:#fff;min-height:38px;padding:3px 4px;font-size:10px;color:var(--muted)}
.day b{display:block;font-size:10px;color:#a9a29a;font-weight:500}
.dots{display:flex;flex-wrap:wrap;gap:2px;margin-top:2px}
.dot{width:7px;height:7px;border-radius:50%}
table{width:calc(100% - 64px);margin:0 32px;border-collapse:collapse;font-size:13px;background:#fff;
      border:1px solid var(--line);border-radius:12px;overflow:hidden}
th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);background:#faf7f0}
tr:last-child td{border-bottom:0}
.lang,.state{font-size:11px;padding:2px 7px;border-radius:999px;display:inline-block}
.lang{background:#eef1f8;color:var(--navy)}
.card{margin:0 32px 14px;border:1px solid var(--line);border-radius:12px;background:#fff;padding:16px 18px}
.card h4{margin:0 0 6px;font-size:16px;letter-spacing:-.1px}
.card .meta{font-size:12px;color:var(--muted);margin-bottom:8px}
.card .desc{font-size:13.5px;color:#31384a;margin:0 0 8px}
.card .excerpt{font-size:13px;color:var(--muted);margin:0;border-left:2px solid var(--amber);padding-left:10px}
.path{font-family:ui-monospace,Menlo,monospace;font-size:11px;color:#8b8f98}
footer{padding:24px 32px 40px;color:var(--muted);font-size:12px}
a{color:var(--navy)}
""".strip()


def month_grid(year: int, month: int, rows: list[dict]) -> str:
    first = dt.date(year, month, 1)
    days_in = (dt.date(year + (month == 12), (month % 12) + 1, 1) - dt.timedelta(days=1)).day
    by_day: dict[int, list[dict]] = {}
    for r in rows:
        if r["when"] and r["when"].astimezone(AEDT).date().month == month \
                and r["when"].astimezone(AEDT).date().year == year:
            by_day.setdefault(r["when"].astimezone(AEDT).day, []).append(r)
    cells = []
    for i in range(first.weekday()):
        cells.append('<div class="day"></div>')
    for d in range(1, days_in + 1):
        dots = "".join(
            f'<span class="dot" style="background:{STATE_STYLE[r["state"]][0]}" '
            f'title="{html.escape(r["post"]["slug"])} · {r["state"]} · {r["channel"]}"></span>'
            for r in by_day.get(d, []))
        cells.append(f'<div class="day"><b>{d}</b><div class="dots">{dots}</div></div>')
    name = first.strftime("%B %Y")
    return (f'<div class="month"><h3>{name}</h3><div class="days">'
            + "".join(cells) + "</div></div>")


def draft_card(path: pathlib.Path) -> str:
    fm = sp._front_matter(path)
    title = html.escape(fm.get("title", path.stem))
    desc = html.escape(fm.get("description", ""))
    excerpt = html.escape(fm.get("excerpt", ""))
    slug = fm.get("slug", path.stem)
    img = fm.get("image", "")
    img_ok = (ROOT / "app" / img.lstrip("/")).is_file()
    flags = []
    flags.append("title approved" if fm.get("approved") else "title not approved")
    flags.append("art ready" if img_ok else "art pending")
    flags.append(f"image: {img}" if img else "no image")
    return f"""<div class="card">
  <h4>{title}</h4>
  <div class="meta">{html.escape(slug)} · {html.escape(fm.get('category',''))} · {' · '.join(flags)}</div>
  <p class="desc">{desc}</p>
  <p class="excerpt">{excerpt}</p>
  <p class="path">{path.relative_to(ROOT)}</p>
</div>"""


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    rows = sp.calendar(now)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1

    grid = "".join(month_grid(now.astimezone(AEDT).year, m, rows)
                   for m in range(now.astimezone(AEDT).month,
                                  now.astimezone(AEDT).month + MONTHS - 1)
                   if m <= 12) or ""
    if now.astimezone(AEDT).month + MONTHS - 1 > 12:
        for m in range(1, (now.astimezone(AEDT).month + MONTHS - 1) - 12 + 1):
            grid += month_grid(now.astimezone(AEDT).year + 1, m, rows)

    upcoming = [r for r in rows if r["state"] in ("due", "scheduled")][:20]
    table_rows = "".join(
        "<tr>"
        f"<td>{(r['when'].astimezone(AEDT).strftime('%d %b %H:%M') if r['when'] else '—')}</td>"
        f"<td><span class='lang'>{r['post']['lang']}</span></td>"
        f"<td>{html.escape(r['post']['fm'].get('title',''))}</td>"
        f"<td>{html.escape(r['channel'])}</td>"
        f"<td><span class='state' style='background:{STATE_STYLE[r['state']][1]};"
        f"color:{STATE_STYLE[r['state']][0]}'>{r['state']}</span></td>"
        f"<td class='path'>{html.escape(r['post']['slug'])}</td>"
        "</tr>" for r in upcoming)

    drafts = "".join(draft_card(p) for p in sorted(DRAFTS.glob("*.md"))) if DRAFTS.exists() else ""
    pills = "".join(f'<span class="pill">{k}: <b>{v}</b></span>' for k, v in sorted(counts.items()))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Visa2AU — publishing calendar</title><style>{CSS}</style></head><body>
<header>
  <h1>Publishing calendar</h1>
  <div class="sub">Built {dt.datetime.now(AEDT).strftime('%d %B %Y, %H:%M')} Sydney ·
    source: cms/blog + cms/blog-ru + cms/blog-fr · regenerate with
    <code>python3 scripts/build_review_calendar.py</code></div>
  <div class="counts">{pills}</div>
</header>
<h2>Next four months</h2>
<div class="grid">{grid}</div>
<h2>Due and scheduled</h2>
<table><thead><tr><th>when (Sydney)</th><th>lang</th><th>title</th><th>channel</th>
<th>state</th><th>slug</th></tr></thead><tbody>{table_rows}</tbody></table>
<h2>Drafts awaiting approval</h2>
{drafts or '<p class="sub" style="margin:0 32px">No drafts.</p>'}
<footer>Colours: <b>backlog</b> grey, <b>scheduled</b> navy, <b>due</b> amber,
<b>sent</b> green. The page is generated outside the repository on purpose — Cloudflare Pages
serves the repo, and a review page must never be public.</footer>
</body></html>""", encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB) · "
          + " · ".join(f"{k}: {v}" for k, v in sorted(counts.items())))
    return 0


if __name__ == "__main__":
    sys.exit(main())
