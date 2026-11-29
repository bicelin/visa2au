#!/usr/bin/env python3
"""Build the local review page: every post's text, its photo, and the real schedule.

Two corrections over the first version, both from the user's report that the
calendar disagreed with what had actually been published:

1. **"Due" was conflating two different events.** A post becomes *live on the site*
   when CI builds and deploys it; it becomes *sent* when the social publisher posts
   it. The first version only knew the front-matter date, so articles published
   overnight still read "due" — the site had them, the social ledger did not.
   This page carries both axes: `site` (live / not live) and `social`
   (sent / due / scheduled / backlog).
2. **The time was a guess** (`date` at 09:00 Sydney + 10 minutes). The honest
   source is git: the commit that last touched the built page is when it really
   went out. `git log -1 --format=%cI -- app/blog/<slug>.html`.

It also shows what was asked for and was missing: **all the text** and **the photo**
— hero thumbnails for published posts, and the candidate pool for any draft whose
art has already been generated.

    python3 scripts/build_review_page.py

Output: ~/Documents/Visa2AU review/calendar.html — outside the repo on purpose,
because Cloudflare Pages serves the repository.
"""
from __future__ import annotations

import datetime as dt
import html
import pathlib
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_blog as bb  # noqa: E402
import social_publish as sp  # noqa: E402

OUT = pathlib.Path.home() / "Documents/Visa2AU review/calendar.html"
SCRATCH = pathlib.Path.home() / ".hermes/cache/scratch"
DRAFTS = ROOT / "cms/_drafts"
AEDT = dt.timezone(dt.timedelta(hours=11))

CSS = """
:root{--navy:#1a2744;--cream:#fbf6ed;--amber:#f0a000;--ink:#12161f;--muted:#6c7380;--line:#e3dccd}
*{box-sizing:border-box}
body{margin:0;font:15px/1.62 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;
     color:var(--ink);background:var(--cream)}
header{padding:26px 32px 16px;border-bottom:1px solid var(--line)}
h1{margin:0 0 4px;font-size:22px;letter-spacing:-.2px}
h2{margin:34px 32px 12px;font-size:14px;text-transform:uppercase;letter-spacing:.09em;color:var(--muted)}
.sub{color:var(--muted);font-size:13px}
.pill{display:inline-block;font-size:12px;padding:4px 10px;border-radius:999px;background:#fff;
      border:1px solid var(--line);margin:4px 6px 0 0}
.post{margin:0 32px 20px;border:1px solid var(--line);border-radius:14px;background:#fff;overflow:hidden}
.post img.hero{width:100%;height:auto;display:block;background:#e9e2d4}
.body{padding:16px 18px 8px}
.body h3{margin:0 0 6px;font-size:17px;letter-spacing:-.15px;line-height:1.35}
.meta{font-size:12px;color:var(--muted);margin-bottom:10px}
.tag{font-size:11px;padding:2px 8px;border-radius:999px;margin-right:6px;display:inline-block}
.live{background:#eafaf1;color:#12704a}.notlive{background:#fdf0e8;color:#c1622b}
.sent{background:#eafaf1;color:#12704a}.due{background:#fff4d6;color:#8a5b00}
.sched{background:#eef1f8;color:#1a2744}.backlog{background:#f2f2f4;color:#8b8f98}
details{margin:6px 18px 16px}
summary{cursor:pointer;font-size:13px;color:var(--navy);font-weight:600;padding:6px 0}
article{font-size:14.5px;color:#262c3a;border-top:1px solid var(--line);padding-top:12px}
article h2{font-size:16px;margin:18px 0 6px;text-transform:none;letter-spacing:0;color:var(--ink)}
article h3{font-size:15px;margin:16px 0 4px}
article p{margin:0 0 10px}
article table{border-collapse:collapse;width:100%;font-size:13px;margin:8px 0 12px}
article th,article td{border:1px solid var(--line);padding:6px 8px;text-align:left}
article code{background:#f6f1e6;padding:1px 5px;border-radius:4px;font-size:12.5px}
.pool{display:grid;grid-template-columns:repeat(auto-fill,minmax(215px,1fr));gap:8px;padding:0 18px 16px}
.pool img{width:100%;border-radius:8px;border:1px solid var(--line);display:block}
footer{padding:26px 32px 44px;color:var(--muted);font-size:12px}
"""


def git_published(rel: str) -> dt.datetime | None:
    """When the built page really went out: the commit that last touched it."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cI", "--", rel],
                             cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        return dt.datetime.fromisoformat(out) if out else None
    except Exception:
        return None


def is_live(url: str) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD",
                                     headers={"User-Agent": "visa2au-review/1.0"})
        with urllib.request.urlopen(req, timeout=12) as r:
            return r.status == 200
    except Exception:
        return False


def body_of(path: pathlib.Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text[text.index("\n---", 4) + 4:]


def photo_meta(img: str) -> str:
    if not img:
        return ""
    f = ROOT / "app" / img
    if not f.is_file():
        return "· <i>not in the repo yet</i>"
    try:
        from PIL import Image
        im = Image.open(f)
        return f"· {im.size[0]}×{im.size[1]} · {f.stat().st_size // 1024} KB"
    except Exception:
        return f"· {f.stat().st_size // 1024} KB"


def state_tags(site_ok: bool, social: str) -> str:
    site = ("<span class='tag live'>site: live</span>" if site_ok
            else "<span class='tag notlive'>site: not live</span>")
    cls = {"sent": "sent", "due": "due", "scheduled": "sched"}.get(social, "backlog")
    return site + f"<span class='tag {cls}'>social: {html.escape(social)}</span>"


def post_card(row: dict) -> str:
    p = row["post"]
    fm = p["fm"]
    rel = pathlib.Path("app/blog") / f"{p['slug']}.html"
    url = sp.url_for(p)
    site_ok = is_live(url)
    published = git_published(str(rel)) if (ROOT / rel).exists() else None
    built = published.astimezone(AEDT).strftime("%d %b, %H:%M") if published else "—"
    editorial = html.escape(str(fm.get("date", "—")))
    img = (fm.get("image") or "").lstrip("/")
    thumb = ""
    if img and (ROOT / "app" / img).is_file():
        thumb = (f'<img class="hero" loading="lazy" alt="" '
                 f'src="{bb.cdn_img(img, 760, quality=70)}">')
    return f"""<div class="post">{thumb}<div class="body">
  <h3>{html.escape(fm.get('title',''))}</h3>
  <div class="meta">{state_tags(site_ok, row['state'])}
    <span class="tag backlog">{html.escape(p['lang'])}</span>
    <span class="tag backlog">{html.escape(row['channel'])}</span><br>
    editorial date {editorial} · last build {built} · {html.escape(fm.get('category',''))} ·
    {html.escape(str(fm.get('reading_time','?')))} min ·
    <a href="{url}">{url}</a><br>
    <b>Photo:</b> {html.escape(img or 'none')} {photo_meta(img)}</div>
  </div>
  <details><summary>Read the text</summary><article>{bb.render_markdown(body_of(p['path']))}</article></details>
</div>"""


def draft_card(path: pathlib.Path) -> str:
    fm = bb.parse_md(path)
    fm = fm[0] if isinstance(fm, tuple) else fm
    title = html.escape(fm.get("title", path.stem))
    slug = fm.get("slug", path.stem)
    img = (fm.get("image") or "").lstrip("/")
    art = "art ready" if (ROOT / "app" / img).is_file() else "art pending"
    # any candidate pool generated for this post, shown as tiles
    pool = ""
    for d in sorted(SCRATCH.glob("blog-art-*")):
        sheet = d / "contact-sheet.jpg"
        if not sheet.exists():
            continue
        if not any(tok in d.name for tok in ("8503", "onshore")) and "8503" not in slug:
            continue
        if "8503" in slug and "8503" not in d.name:
            continue
        tiles = "".join(f'<a href="{t}"><img loading="lazy" alt="" src="{t}"></a>'
                        for t in sorted(d.glob("*.jpg")) if t.name != "contact-sheet.jpg")
        pool += f'<div class="pool">{tiles}</div>'
    return f"""<div class="post"><div class="body">
  <h3>{title}</h3>
  <div class="meta"><span class="tag notlive">draft</span>
    <span class="tag due">{art}</span>
    <span class="tag backlog">{html.escape(fm.get('category',''))}</span><br>
    not published · {html.escape(slug)} · <b>Photo:</b> {html.escape(img or 'none')}</div>
  <p class="sub">{html.escape(fm.get('description',''))}</p></div>{pool}
  <details open><summary>Read the text</summary><article>{bb.render_markdown(body_of(path))}</article></details>
</div>"""


def main() -> int:
    now = dt.datetime.now(dt.timezone.utc)
    rows = [r for r in sp.calendar(now) if r["post"]["lang"] == "en"]

    def pub(r):
        return git_published(f"app/blog/{r['post']['slug']}.html") or \
            dt.datetime.min.replace(tzinfo=dt.timezone.utc)

    rows.sort(key=pub, reverse=True)
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1

    drafts = "".join(draft_card(p) for p in sorted(DRAFTS.glob("*.md"))) if DRAFTS.exists() else ""

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Visa2AU — posts, photos and schedule</title><style>{CSS}</style></head><body>
<header><h1>Posts, photos and the real schedule</h1>
<div class="sub">Built {dt.datetime.now(AEDT).strftime('%d %B %Y, %H:%M')} Sydney ·
  the repo holds no true publish timestamp: <b>editorial date</b> comes from the front matter,
  <b>last build</b> from the commit that touched the built page. CI rebuilds every page in one
  commit, so "last build" is when the whole site was rebuilt, not when this article first went
  live — which is exactly why the first calendar disagreed with you · regenerate with
  <code>python3 scripts/build_review_page.py</code></div>
<div>{''.join(f'<span class="pill">{k}: <b>{v}</b></span>' for k, v in sorted(counts.items()))}
<span class="pill">site and social tracked separately</span></div></header>
<h2>Published</h2>
{''.join(post_card(r) for r in rows)}
<h2>Drafts — awaiting title approval and art</h2>
{drafts or '<p class="sub" style="margin:0 32px">No drafts.</p>'}
<footer>Amber “social: due” means the article is on the site but its channel post has not gone
out — not that the article is unpublished. Photographs are served through Cloudflare Image
Resizing, so these thumbnails are the 760px variant, not the masters.</footer>
</body></html>""", encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
