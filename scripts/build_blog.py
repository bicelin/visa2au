#!/usr/bin/env python3
"""Build the static blog from Markdown sources.

Reads cms/blog/*.md plus the translated sources cms/blog-ru/*.md and
cms/blog-fr/*.md (YAML front matter + Markdown body) and regenerates:
  - app/blog/<slug>.html      (EN, from scripts/blog_template.html)
  - app/blog/<slug>.md        (raw markdown twin, front matter intact)
  - app/ru/blog/<slug>.html   (RU, from scripts/blog_template_ru.html)
  - app/ru/blog/<slug>.md     (raw markdown twin)
  - app/fr/blog/<slug>.html   (FR, from scripts/blog_template_fr.html)
  - app/fr/blog/<slug>.md     (raw markdown twin)
  - app/ru/blog.html          (RU index, from scripts/blog_index_template_ru.html)
  - app/fr/blog.html          (FR index, from scripts/blog_index_template_fr.html)
  - the post-card grid in app/blog.html (EN only, sorted newest first)
  - the blog entries in app/search-index.json (EN only, slug order)

Each language manages only its own output directory, including orphan
cleanup. Pure Python 3 stdlib. Idempotent: re-running produces identical
output.
"""
import glob
import html
import json
import os
import re
import shutil

import blog_art  # noqa: E402  (alt text per image, per language)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = "https://visa2.au"

# --- Image delivery ---------------------------------------------------------
# Blog card thumbnails were shipping raw JPEGs (1344x683, up to 121 KB) into a
# 378x192 box, and the blog hero motif was a 768x768 346 KB PNG rendered at
# 80x80. Both are served through Cloudflare Image Resizing instead, which
# negotiates AVIF/WebP by Accept header and resizes at the edge (measured:
# card 93 KB -> 19 KB AVIF; motif 346 KB -> 5.3 KB AVIF). onerror=redirect
# falls back to the original file if resizing ever fails.
CARD_WIDTHS = (400, 756, 1024)          # 1x phone / 2x phone / lg column
MOTIF_WIDTH = 160                        # 80x80 display at 2x


def cdn_img(path, width, quality=72):
    """Cloudflare Image Resizing URL for a zone-relative asset path."""
    return (f"/cdn-cgi/image/width={width},quality={quality},format=auto,"
            f"onerror=redirect/{path.lstrip('/')}")


HERO_WIDTHS = (768, 1152, 1536)          # 1x / 1.5x / 2x of the 768px column
HERO_SIZES = "(min-width: 1024px) 768px, 92vw"


def hero_tag(img, lang, width, height):
    """The article hero is the LCP element: served through Cloudflare Image
    Resizing (a 122 KB JPEG becomes ~27 KB AVIF at this size), eager,
    high-priority, with real width/height so nothing shifts while it loads."""
    path = img.lstrip("/")
    src = cdn_img(path, 1152, quality=78)
    srcset = ", ".join(f"{cdn_img(path, w, quality=78)} {w}w" for w in HERO_WIDTHS)
    alt = blog_art.alt_for(path, lang)
    return (
        f'<img src="{src}" srcset="{srcset}" sizes="{HERO_SIZES}" '
        f'alt="{html.escape(alt, quote=True)}" class="mt-8 w-full rounded-2xl object-cover" '
        f'loading="eager" fetchpriority="high" decoding="async" '
        f'width="{width}" height="{height}">'
    )


def hero_preload(img):
    path = img.lstrip("/")
    srcset = ", ".join(f"{cdn_img(path, w, quality=78)} {w}w" for w in HERO_WIDTHS)
    return (f'<link rel="preload" as="image" imagesrcset="{srcset}" '
            f'imagesizes="{HERO_SIZES}" fetchpriority="high">')


def card_img_attrs(first):
    """The newest card is the /blog mobile LCP element: it must be eager and
    high-priority, otherwise the lazy attribute alone delays LCP discovery
    (measured 454 ms of resource load delay). Every other card stays lazy."""
    if first:
        return 'loading="eager" fetchpriority="high" decoding="async"'
    return 'loading="lazy" decoding="async"'


CARD_SIZES = "(min-width:1024px) 33vw, (min-width:768px) 50vw, 92vw"


def card_fields(img, first):
    """Template fields for one card image: edge-resized src/srcset + load hints."""
    img = img.lstrip("/")
    return {
        "img_src": cdn_img(img, 756),
        "img_srcset": ", ".join(f"{cdn_img(img, w)} {w}w" for w in CARD_WIDTHS),
        "img_sizes": CARD_SIZES,
        "img_attrs": card_img_attrs(first),
    }



MONTHS_LONG = [
    "January", "February", "March", "April", "May", "June", "July",
    "August", "September", "October", "November", "December",
]
MONTHS_SHORT = [m[:3] for m in MONTHS_LONG]
MONTHS_RU = [  # genitive case for dates
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
]
MONTHS_FR = [
    "janvier", "février", "mars", "avril", "mai", "juin", "juillet",
    "août", "septembre", "octobre", "novembre", "décembre",
]

# Per-language blog pipelines. "en" additionally maintains app/blog.html and
# the blog entries in app/search-index.json; ru/fr also rebuild their own
# localized blog index pages (translated posts only).
LANGS = [
    {
        "lang": "en",
        "src": "cms/blog",
        "template": "scripts/blog_template.html",
        "out": "app/blog",
        "url": SITE + "/blog/{slug}",
        "rel_prefix": "../",
    },
    {
        "lang": "ru",
        "src": "cms/blog-ru",
        "template": "scripts/blog_template_ru.html",
        "out": "app/ru/blog",
        "url": SITE + "/ru/blog/{slug}",
        "rel_prefix": "../../",
        "index_template": "scripts/blog_index_template_ru.html",
        "index_out": "app/ru/blog.html",
        "index_img_prefix": "../",
        "index_img_alt": "Обложка статьи",
        "index_reading": "мин чтения",
    },
    {
        "lang": "fr",
        "src": "cms/blog-fr",
        "template": "scripts/blog_template_fr.html",
        "out": "app/fr/blog",
        "url": SITE + "/fr/blog/{slug}",
        "rel_prefix": "../../",
        "index_template": "scripts/blog_index_template_fr.html",
        "index_out": "app/fr/blog.html",
        "index_img_prefix": "../",
        "index_img_alt": "Image d'illustration",
        "index_reading": "min de lecture",
    },
]


# ---------------------------------------------------------------- front matter

def parse_md(path):
    text = open(path, encoding="utf-8").read()
    assert text.startswith("---\n"), path
    end = text.index("\n---\n", 4)
    fm = {}
    for line in text[4:end].splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
            value = value[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        fm[key.strip()] = value
    body = text[end + 5:].strip("\n")
    fm["reading_time"] = int(fm.get("reading_time") or 5)
    return fm, body


# ------------------------------------------------------------------- markdown

def slugify(text):
    s = re.sub(r"[^\w\s-]", "", text.lower())
    return re.sub(r"\s", "-", s).strip("-")


def render_inline(text):
    text = html.escape(text, quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\*(.+?)\*", r"<em>\1</em>", text)
    text = re.sub(r"\[(.+?)\]\((.+?)\)", r'<a href="\2">\1</a>', text)
    return text


def render_markdown(md):
    """Render the limited Markdown used in cms/blog: ## / ### headings,
    paragraphs, - and 1. lists, > quotes, **strong**, *em*, links."""
    out = []
    for block in re.split(r"\n\s*\n", md):
        block = block.strip("\n")
        if not block:
            continue
        lines = block.splitlines()
        if block.startswith("### "):
            t = render_inline(block[4:].strip())
            out.append(f'<h3 id="{slugify(html.unescape(re.sub(r"<[^>]+>", "", t)))}">{t}</h3>')
        elif block.startswith("## "):
            t = render_inline(block[3:].strip())
            out.append(f'<h2 id="{slugify(html.unescape(re.sub(r"<[^>]+>", "", t)))}">{t}</h2>')
        elif block.startswith("> "):
            inner = "\n".join(l[2:] for l in lines)
            out.append(f"<blockquote>{render_inline(inner)}</blockquote>")
        elif all(re.match(r"\d+\. ", l) for l in lines):
            items = "\n".join(
                "<li>" + render_inline(re.sub(r"^\d+\. ", "", l)) + "</li>"
                for l in lines
            )
            out.append(f"<ol>\n{items}\n</ol>")
        elif all(l.startswith("- ") for l in lines):
            items = "\n".join("<li>" + render_inline(l[2:]) + "</li>" for l in lines)
            out.append(f"<ul>\n{items}\n</ul>")
        elif all(l.lstrip().startswith("|") for l in lines) and len(lines) >= 2:
            def cells(row):
                return [c.strip() for c in row.strip().strip("|").split("|")]
            header = cells(lines[0])
            body = [cells(r) for r in lines[2:]]
            thead = "".join(f"<th>{render_inline(c)}</th>" for c in header)
            rows = "\n".join(
                "<tr>" + "".join(f"<td>{render_inline(c)}</td>" for c in r) + "</tr>"
                for r in body
            )
            out.append(
                '<table class="fee-table">\n<thead><tr>'
                + thead
                + "</tr></thead>\n<tbody>\n"
                + rows
                + "\n</tbody></table>"
            )
        elif len(lines) == 1 and re.match(
            r'^!\[(.+?)\]\((\S+?)(?:\s+"(.+?)")?\)$', block
        ):
            m = re.match(r'^!\[(.+?)\]\((\S+?)(?:\s+"(.+?)")?\)$', block)
            alt, src, caption = m.group(1), m.group(2), m.group(3)
            w, h = img_size("app" + src) if src.startswith("/") else (0, 0)
            dims = f' width="{w}" height="{h}"' if w and h else ""
            if src.endswith(".svg"):
                # Vector diagrams are served as-is: the CDN resizer cannot transform SVG.
                tag = (f'<img src="{html.escape(src, quote=True)}" '
                       f'alt="{html.escape(alt, quote=True)}" '
                       f'loading="lazy" decoding="async"{dims}>')
            else:
                path = src.lstrip("/")
                srcset = ", ".join(f"{cdn_img(path, x)} {x}w" for x in CARD_WIDTHS)
                tag = (f'<img src="{cdn_img(path, 1024)}" srcset="{srcset}" '
                       f'sizes="{HERO_SIZES}" alt="{html.escape(alt, quote=True)}" '
                       f'loading="lazy" decoding="async"{dims}>')
            # The raster is 2x and the page scales it to the column, so on a
            # phone the dense diagrams land near 50% with 7 px labels. Link the
            # image to its own file: one tap opens the full-size PNG, where the
            # browser's zoom and pinch act on the image, not on the whole page.
            if src.lower().endswith(".png"):
                tag = (
                    f'<a class="post-figure__open" href="{html.escape(src, quote=True)}"'
                    f' target="_blank" rel="noopener">{tag}</a>'
                )
            cap = (
                f"<figcaption>{render_inline(caption)}</figcaption>"
                if caption else ""
            )
            # Styling lives in blog_template.html (.post-figure), not inline.
            out.append(
                '<figure class="post-figure">'
                f'<div class="post-figure__frame">{tag}</div>{cap}</figure>'
            )
        else:
            # A block that begins like a figure but matches nothing is a typo
            # (an `alt|path`, a stray bracket): rendering it as a paragraph ships
            # a literal "![…" into the page. Fail the build instead.
            if block.startswith("!["):
                raise ValueError(
                    "malformed figure block, expected ![alt](/path \"caption\"): "
                    + block[:140]
                )
            inner = "\n".join(render_inline(l) for l in lines)
            out.append(f"<p>{inner}</p>")
    return "\n".join(out)



# ---------------------------------------------------------------- image size

def img_size(path):
    """Read pixel dimensions from a JPEG/PNG without third-party libs.
    Used to emit width/height on the featured image so the layout reserves
    space and does not shift when the image loads (CLS)."""
    with open(path, "rb") as f:
        data = f.read(200000)
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    head = data[:4000].decode("utf-8", "replace")
    if "<svg" in head:
        vb = re.search(r'viewBox="\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)\s+([\d.]+)\s*"', head)
        if vb:
            return int(float(vb.group(1))), int(float(vb.group(2)))
    i = 2
    while i < len(data) - 9:
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB,
                      0xCD, 0xCE, 0xCF):
            h = int.from_bytes(data[i + 5:i + 7], "big")
            w = int.from_bytes(data[i + 7:i + 9], "big")
            return w, h
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg = int.from_bytes(data[i + 2:i + 4], "big")
        i += 2 + seg
    return 0, 0

# ---------------------------------------------------------------------- build

def fmt_long(iso):
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{d} {MONTHS_LONG[m - 1]} {y}"


def fmt_short(iso):
    y, m, d = (int(x) for x in iso.split("-"))
    return f"{d} {MONTHS_SHORT[m - 1]} {y}"


def meta_line(fm, lang):
    y, m, d = (int(x) for x in fm["date"].split("-"))
    author = fm["author"]
    rt = fm["reading_time"]
    if lang == "ru":
        return f"{author} · {d} {MONTHS_RU[m - 1]} {y} г. · {rt} мин чтения"
    if lang == "fr":
        return f"{author} · {d} {MONTHS_FR[m - 1]} {y} · {rt} min de lecture"
    return f"{author} · {d} {MONTHS_LONG[m - 1]} {y} · {rt} min read"


def json_str(s):
    return json.dumps(s, ensure_ascii=False)[1:-1]


def render_post(template, fm, body_html, cfg):
    slug = fm["slug"]
    img = fm["image"].lstrip("/")  # e.g. imgs/hero-coast.jpg
    page = template

    # Conditional hreflang for locale twins: only emit when the translated
    # page actually exists (avoids hreflang pointing at 404s).
    def twin_exists(tlang):
        return os.path.isfile(os.path.join(ROOT, "app", tlang, "blog", slug + ".html"))

    hreflang_ru = ""
    hreflang_fr = ""
    if cfg["lang"] != "ru" and twin_exists("ru"):
        hreflang_ru = f'<link rel="alternate" hreflang="ru" href="https://visa2.au/ru/blog/{slug}">'
    if cfg["lang"] != "fr" and twin_exists("fr"):
        hreflang_fr = f'<link rel="alternate" hreflang="fr" href="https://visa2.au/fr/blog/{slug}">'
    page = page.replace("{{HREFLANG_RU}}", hreflang_ru)
    page = page.replace("{{HREFLANG_FR}}", hreflang_fr)
    page = page.replace("{{TITLE_HTML}}", html.escape(fm["title"], quote=False))
    page = page.replace("{{TITLE_JSON}}", json_str(fm["title"]))
    page = page.replace("{{DESC_HTML}}", html.escape(fm["description"], quote=False))
    page = page.replace("{{DESC_JSON}}", json_str(fm["description"]))
    page = page.replace("{{URL_ABS}}", cfg["url"].format(slug=slug))
    page = page.replace("{{SLUG}}", slug)
    page = page.replace("{{AUTHOR}}", fm["author"])
    page = page.replace("{{DATE_JSON}}", f"{fm['date']}T00:00:00.000Z")
    page = page.replace("{{CATEGORY}}", fm["category"])
    page = page.replace("{{META_LINE}}", meta_line(fm, cfg["lang"]))
    page = page.replace("{{IMAGE_REL}}", cfg["rel_prefix"] + img)
    page = page.replace("{{IMAGE_ABS}}", f"{SITE}/{img}")
    page = page.replace("{{BODY}}", body_html)
    w, h = img_size(os.path.join(ROOT, "app", img))
    page = page.replace("{{IMAGE_W}}", str(w or 1344))
    page = page.replace("{{IMAGE_H}}", str(h or 768))
    # hero: edge-resized srcset, real alt text per language, and a preload so
    # the LCP image is discovered in the head instead of after the markup
    page = page.replace("{{IMAGE_TAG}}", hero_tag(img, cfg["lang"], w or 1536, h or 864))
    page = page.replace("{{IMAGE_PRELOAD}}", hero_preload(img))
    return page


CARD = (
    '<a href="./blog/{slug}.html" class="reveal group flex flex-col overflow-hidden'
    " rounded-2xl border border-navy-800/10 bg-white transition hover:-translate-y-1"
    " hover:shadow-lg dark:border-white/10 dark:bg-navy-900\"> "
    '<div class="h-48 overflow-hidden bg-navy-800"> '
    '<img src="{img_src}" srcset="{img_srcset}" sizes="{img_sizes}" {img_attrs}'
    ' alt="{img_alt_text}" class="h-full w-full'
    ' object-cover transition group-hover:scale-105"> </div> '
    '<div class="flex flex-1 flex-col p-5"> '
    '<p class="font-tech text-xs font-semibold uppercase tracking-wider'
    ' text-gold-600 dark:text-gold-400">{category}</p> '
    '<h2 class="mt-1.5 font-display text-lg font-bold leading-snug text-navy-800'
    ' dark:text-white">{title}</h2> '
    '<p class="mt-2 line-clamp-3 flex-1 text-sm text-slate-600'
    ' dark:text-slate-400">{desc}</p> '
    '<p class="mt-4 font-tech text-xs text-slate-400">{author} \u00b7 {date}'
    " \u00b7 {reading} min read</p> </div> </a>"
)

# Localized variant for the ru/fr index pages: image path and meta line use
# the language's own prefixes/labels (see LANGS index_* keys).
CARD_LOC = (
    '<a href="./blog/{slug}.html" class="reveal group flex flex-col overflow-hidden'
    " rounded-2xl border border-navy-800/10 bg-white transition hover:-translate-y-1"
    " hover:shadow-lg dark:border-white/10 dark:bg-navy-900\"> "
    '<div class="h-48 overflow-hidden bg-navy-800"> '
    '<img src="{img_src}" srcset="{img_srcset}" sizes="{img_sizes}" {img_attrs}'
    ' alt="{img_alt_text}" class="h-full w-full'
    ' object-cover transition group-hover:scale-105"> </div> '
    '<div class="flex flex-1 flex-col p-5"> '
    '<p class="font-tech text-xs font-semibold uppercase tracking-wider'
    ' text-gold-600 dark:text-gold-400">{category}</p> '
    '<h2 class="mt-1.5 font-display text-lg font-bold leading-snug text-navy-800'
    ' dark:text-white">{title}</h2> '
    '<p class="mt-2 line-clamp-3 flex-1 text-sm text-slate-600'
    ' dark:text-slate-400">{desc}</p> '
    '<p class="mt-4 font-tech text-xs text-slate-400">{author} \u00b7 {date}'
    " \u00b7 {reading} {reading_label}</p> </div> </a>"
)


def fmt_card_date(iso, lang):
    y, m, d = (int(x) for x in iso.split("-"))
    if lang == "ru":
        return f"{d} {MONTHS_RU[m - 1]} {y} г."
    if lang == "fr":
        return f"{d} {MONTHS_FR[m - 1]} {y}"
    return f"{d} {MONTHS_SHORT[m - 1]} {y}"


def write_if_changed(path, content):
    if os.path.exists(path) and open(path, encoding="utf-8").read() == content:
        return False
    open(path, "w", encoding="utf-8").write(content)
    return True


def main():
    changed = []
    posts_en = []
    content_index = []  # all langs, for app/content-index.json

    # 1. post pages, per language (each language manages only its own dir)
    for cfg in LANGS:
        template = open(os.path.join(ROOT, cfg["template"]), encoding="utf-8").read()
        posts = []
        for path in sorted(glob.glob(os.path.join(ROOT, cfg["src"], "*.md"))):
            fm, md = parse_md(path)
            fm.setdefault("slug", os.path.basename(path)[:-3])
            posts.append((fm, md))
            content_index.append(
                {
                    "slug": fm["slug"],
                    "lang": cfg["lang"],
                    "title": fm["title"],
                    "date": fm["date"],
                    "category": fm["category"],
                    "description": fm.get("description", fm.get("excerpt", "")),
                }
            )
        if cfg["lang"] == "en":
            posts_en = posts

        out_dir = os.path.join(ROOT, cfg["out"])
        os.makedirs(out_dir, exist_ok=True)
        live_slugs = set()
        for fm, md in posts:
            live_slugs.add(fm["slug"])
            page = render_post(template, fm, render_markdown(md), cfg)
            dest = os.path.join(out_dir, fm["slug"] + ".html")
            if write_if_changed(dest, page):
                changed.append(dest)

        # 1a-ii. raw markdown twins (front matter intact) for agent
        # content negotiation via functions/_middleware.ts
        for path in glob.glob(os.path.join(ROOT, cfg["src"], "*.md")):
            dest = os.path.join(out_dir, os.path.basename(path))
            if not (os.path.exists(dest) and
                    open(dest, encoding="utf-8").read() ==
                    open(path, encoding="utf-8").read()):
                shutil.copyfile(path, dest)
                changed.append(dest)

        # 1b. remove pages whose source was deleted (this language only)
        for stale in glob.glob(os.path.join(out_dir, "*.html")):
            if os.path.basename(stale)[:-5] not in live_slugs:
                os.remove(stale)
                changed.append(stale + " (deleted)")
        for stale in glob.glob(os.path.join(out_dir, "*.md")):
            if os.path.basename(stale)[:-3] not in live_slugs:
                os.remove(stale)
                changed.append(stale + " (deleted)")

        # 1c. localized blog index (ru/fr): translated posts only, newest first
        if "index_out" in cfg:
            by_date_loc = sorted(posts, key=lambda p: p[0]["date"], reverse=True)
            cards = "".join(
                CARD_LOC.format(
                    slug=fm["slug"],
                    img_alt_text=blog_art.alt_for(fm["image"], cfg["lang"]),
                    **card_fields(fm["image"], i == 0),
                    title=html.escape(fm["title"], quote=False),
                    category=fm["category"],
                    desc=html.escape(fm["excerpt"], quote=False),
                    author=fm["author"],
                    date=fmt_card_date(fm["date"], cfg["lang"]),
                    reading=fm["reading_time"],
                    reading_label=cfg["index_reading"],
                )
                for i, (fm, _) in enumerate(by_date_loc)
            )
            tmpl = open(
                os.path.join(ROOT, cfg["index_template"]), encoding="utf-8"
            ).read()
            page = tmpl.replace("{{CARDS}}", cards)
            dest = os.path.join(ROOT, cfg["index_out"])
            if write_if_changed(dest, page):
                changed.append(dest)

    posts = posts_en

    # 2. blog.html card grid (date desc)
    by_date = sorted(posts, key=lambda p: p[0]["date"], reverse=True)
    cards = "".join(
        CARD.format(
            slug=fm["slug"],
            **card_fields(fm["image"], i == 0),
            img_alt_text=blog_art.alt_for(fm["image"], "en"),
            title=html.escape(fm["title"], quote=False),
            category=fm["category"],
            desc=html.escape(fm["excerpt"], quote=False),
            author=fm["author"],
            date=fmt_short(fm["date"]),
            reading=fm["reading_time"],
        )
        for i, (fm, _) in enumerate(by_date)
    )
    index_path = os.path.join(ROOT, "app/blog.html")
    index = open(index_path, encoding="utf-8").read()
    pattern = re.compile(
        r'(<div class="grid gap-8 md:grid-cols-2 lg:grid-cols-3"> ).*?( </div> </section>)',
        re.S,
    )
    new_index, n = pattern.subn(lambda m: m.group(1) + cards + m.group(2), index, count=1)
    assert n == 1, "card grid not found in app/blog.html"
    if write_if_changed(index_path, new_index):
        changed.append(index_path)

    # 3. search-index.json blog entries (slug order, compact JSON)
    si_path = os.path.join(ROOT, "app/search-index.json")
    data = json.load(open(si_path, encoding="utf-8"))
    first = next(
        (i for i, e in enumerate(data) if e.get("url", "").startswith("blog/")),
        len(data),
    )
    data = [e for e in data if not e.get("url", "").startswith("blog/")]
    entries = [
        {
            "type": "Guide",
            "title": fm["title"],
            "excerpt": fm["excerpt"],
            "url": f"blog/{fm['slug']}.html",
            "keywords": fm["category"],
        }
        for fm, _ in posts
    ]
    data[first:first] = entries
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if write_if_changed(si_path, blob):
        changed.append(si_path)

    # 4. content-index.json — slug/lang/title/date/category/description for
    # every post in every language (consumed by /api/content?list=1 and the
    # MCP search_posts tool).
    content_index.sort(key=lambda e: (e["lang"], e["slug"]))
    ci_path = os.path.join(ROOT, "app/content-index.json")
    ci_blob = json.dumps(
        {"posts": content_index}, ensure_ascii=False, indent=2
    ) + "\n"
    if write_if_changed(ci_path, ci_blob):
        changed.append(ci_path)

    print(f"{len(posts)} EN posts built; {len(changed)} file(s) updated")
    for c in changed:
        print("  updated", os.path.relpath(c, ROOT))


if __name__ == "__main__":
    main()
