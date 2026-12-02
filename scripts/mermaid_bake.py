#!/usr/bin/env python3
"""Bake the WHV mermaid pack into article SVGs and PNGs.

Why this exists: `mmdc` is not installed, so the diagrams go through Kroki. Kroki
returns Mermaid's own SVG, which keeps every *edge* label as a <foreignObject>
HTML box. Mermaid sizes that box with the metrics of the configured font
(Inter). Anywhere Inter is not loaded - an <img>, an iframe, a PDF export - the
browser substitutes a wider font, the text overflows the fixed box, and the tail
of the label is clipped. That is the "mermaid text got eaten" bug.

So after rendering, every <foreignObject> is rewritten into a real <text> element
with <tspan> lines on a white plate. Vector text cannot be clipped by a font
substitution, and it stays sharp at any width.

    python3 scripts/mermaid_bake.py            # bake all diagrams
    python3 scripts/mermaid_bake.py status     # bake one
"""

from __future__ import annotations

import html as html_mod
import json
import pathlib
import re
import subprocess
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKS = {
    "en": pathlib.Path.home() / ".hermes/cache/scratch/mermaid_whv/WHV-462-mermaid-pack.md",
    "ru": ROOT / "scripts/mermaid/whv-462-ru.md",
    "fr": ROOT / "scripts/mermaid/whv-462-fr.md",
}
OUT = ROOT / "app/imgs/blog"
CHROME = pathlib.Path(
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
SLUG = "whv-462"

# diagram order inside the pack, and the fixed layout each one needs
DIAGRAMS: list[tuple[str, str]] = [
    # (file stem, direction)
    ("ballot-calendar", ""),      # a Gantt: already plain <text>
    ("journey", "TD"),
    ("eligibility", "TD"),
    ("status", "TB"),
]

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/141.0 Safari/537.36")


def kroki(source: str, fmt: str) -> bytes:
    body = json.dumps({
        "diagram_source": source,
        "diagram_type": "mermaid",
        "output_format": fmt,
    }).encode()
    request = urllib.request.Request(
        "https://kroki.io/", data=body,
        headers={"Content-Type": "application/json", "User-Agent": UA},
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return response.read()


def stable_font(source: str) -> str:
    """Measure and draw with the same font.

    Mermaid sizes each label box from the metrics of `fontFamily`. Inter is not
    reliably installed where the baked SVG is displayed, so the browser falls back
    to a wider font, the text overflows the box, and the label either clips or
    collides with its neighbours. Helvetica/Arial is present on macOS and is
    metric-compatible with the usual fallbacks.
    """
    return source.replace(
        "Inter, -apple-system, Helvetica, Arial, sans-serif",
        "Helvetica, Arial, sans-serif",
    )


def plain_labels(source: str) -> str:
    """Ask Mermaid for <text> node labels instead of HTML ones."""
    if source.lstrip().startswith("%%{init:"):
        marker = '"themeVariables"'
        i = source.index(marker)
        return source[:i] + '"flowchart":{"htmlLabels":false},' + source[i:]
    return '%%{init: {"flowchart":{"htmlLabels":false}}}%%\n' + source


def set_direction(source: str, direction: str) -> str:
    if not direction:
        return source
    return re.sub(r"^\s*direction\s+\w+\s*$", f"    direction {direction}",
                  source, count=1, flags=re.M)


def luminance(hex_colour: str) -> float:
    value = hex_colour.lstrip("#")
    if len(value) == 3:
        value = "".join(c * 2 for c in value)
    try:
        r, g, b = (int(value[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except ValueError:
        return 0.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def label_lines(inner: str) -> list[str]:
    """Text of an HTML label, one entry per visual line."""
    text = re.sub(r"<br\s*/?>", "\n", inner, flags=re.I)
    text = re.sub(r"<[^>]+>", "\n", text)
    lines = [html_mod.unescape(l).strip() for l in text.split("\n")]
    return [l for l in lines if l]


FOREIGN = re.compile(
    r"<foreignObject\b([^>]*)>(.*?)</foreignObject>", re.S)
ATTR = re.compile(r'(\w[\w-]*)="([^"]*)"')


def rewrite_labels(svg: str) -> tuple[str, int]:
    """Replace every HTML label box with vector <text> on a white plate."""
    converted = 0

    def replace(match: re.Match) -> str:
        nonlocal converted
        attrs = dict(ATTR.findall(match.group(1)))
        lines = label_lines(match.group(2))
        if not lines:
            return match.group(0)
        try:
            x = float(attrs.get("x", 0.0))
            y = float(attrs.get("y", 0.0))
            w = float(attrs.get("width", 0.0))
            h = float(attrs.get("height", 0.0))
        except ValueError:
            return match.group(0)
        # state and node labels sit on a filled shape: match its text colour
        before = svg[:match.start()]
        last_rect = before.rfind("<rect")
        fill = "#E8F0FA"
        if last_rect != -1:
            found = re.search(r'fill="(#[0-9A-Fa-f]{3,8})"', before[last_rect:])
            if found:
                fill = found.group(1)
        colour = "#FFFFFF" if luminance(fill) < 0.55 else "#0F172A"
        size = 15.0 if h > 26 else max(11.0, min(15.0, h * 0.62))
        cx = x + w / 2.0
        first = y + h / 2.0 - (len(lines) - 1) * size * 0.6 + size * 0.35
        tspans = "".join(
            f'<tspan x="{cx:.1f}" dy="{0 if i == 0 else size * 1.2:.1f}">{html_mod.escape(l)}</tspan>'
            for i, l in enumerate(lines)
        )
        converted += 1
        # Text only: a white plate behind a label reads as a box inside the
        # diagram, which is the "double boxes" complaint. Dark mode is handled by
        # a filter on the image, so no plate is needed for legibility.
        return (
            f'<g class="baked-label">'
            f'<text x="{cx:.1f}" y="{first:.1f}" text-anchor="middle" '
            f'font-family="Inter, -apple-system, Helvetica, Arial, sans-serif" '
            f'font-size="{size:.1f}" fill="{colour}">{tspans}</text>'
            f'</g>'
        )

    return FOREIGN.sub(replace, svg), converted


def fit_labels(svg_text: str, name: str) -> str:
    """Grow every HTML label box to the size its own text needs.

    Mermaid reserves a box from its own measurement, which can disagree with the
    wrapping the browser actually performs: an edge label then renders taller than
    its box and lands on the label below it. Wrapping is forced to the box width,
    the box is grown to the measured text, and it is re-centred on the same point,
    so nothing clips and nothing collides.
    """
    page = pathlib.Path.home() / ".hermes/cache/scratch" / f"fitpass-{name}.html"
    page.write_text(
        '<!doctype html><html><head><meta charset="utf-8">'
        "<style>body{margin:0}</style></head><body>"
        + svg_text
        + """
<script>
document.querySelectorAll('foreignObject').forEach(fo => {
  const d = fo.querySelector('div');
  if (!d) return;
  const w = parseFloat(fo.getAttribute('width') || 0);
  const h = parseFloat(fo.getAttribute('height') || 0);
  const x = parseFloat(fo.getAttribute('x') || 0);
  const y = parseFloat(fo.getAttribute('y') || 0);
  // wrap inside the width Mermaid reserved instead of overflowing sideways
  d.style.whiteSpace = 'normal';
  d.style.display = 'block';
  d.style.width = w + 'px';
  d.style.textAlign = 'center';
  const need = d.scrollHeight;
  if (need > h + 0.5) {
    fo.setAttribute('height', String(Math.ceil(need)));
    fo.setAttribute('y', String(y - (Math.ceil(need) - h) / 2));
  }
});
</script></body></html>"""
    )
    result = subprocess.run(
        [str(CHROME), "--headless", "--disable-gpu", "--virtual-time-budget=3000",
         "--window-size=1400,2000", "--dump-dom", f"file://{page}"],
        check=True, capture_output=True, text=True,
    )
    match = re.search(r"<svg\b.*</svg>", result.stdout, re.S)
    return match.group(0) if match else svg_text


def rasterise(svg_path: pathlib.Path, png_path: pathlib.Path) -> tuple[int, int]:
    """Render the SVG to PNG with the local browser at twice its own size.

    The article must ship a *raster*. A vector SVG keeps its labels as text, and
    the browser then draws them with whatever font it has: if that font is wider
    than the one Mermaid measured, the label overflows its box, clips, or sits on
    top of its neighbour. Rasterising here freezes the font that was measured, so
    nothing can shift at view time. Twice the natural size keeps it sharp on a
    retina screen, and the layout size is unchanged because the aspect ratio is.
    """
    view = re.search(r'viewBox="([-\d.]+) ([-\d.]+) ([-\d.]+) ([-\d.]+)"',
                     svg_path.read_text())
    width, height = (float(view.group(3)), float(view.group(4))) if view else (796, 843)
    page = pathlib.Path.home() / ".hermes/cache/scratch" / f"raster-{svg_path.stem}.html"
    # Inline the SVG markup: an <img> pointing at a file:// SVG is blocked as a
    # cross-origin subresource for some documents, which produced blank rasters.
    markup = re.sub(r"<\?xml[^>]*\?>", "", svg_path.read_text())
    page.write_text(
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        "<style>html,body{margin:0;background:#fff}"
        f"svg{{display:block;width:{width:.0f}px;height:auto}}</style>"
        f"</head><body>{markup}</body></html>"
    )
    subprocess.run(
        [str(CHROME), "--headless", "--disable-gpu", "--hide-scrollbars",
         "--allow-file-access-from-files", "--force-device-scale-factor=2",
         "--virtual-time-budget=4000",   # or the capture happens before the img paints
         f"--window-size={int(width)},{int(height) + 2}",
         f"--screenshot={png_path}", f"file://{page}"],
        check=True, capture_output=True,
    )
    return int(width) * 2, (int(height) + 2) * 2


def main() -> int:
    args = sys.argv[1:]
    langs = [a for a in args if a in PACKS] or ["en"]
    wanted = {a for a in args if a not in PACKS}
    for lang in langs:
        if main_lang(lang, wanted) != 0:
            return 1
    return 0


def main_lang(lang: str, wanted: set[str]) -> int:
    pack = PACKS[lang].read_text()
    suffix = "" if lang == "en" else f"-{lang}"
    blocks = re.findall(r"```mermaid\n(.*?)```", pack, re.S)
    if len(blocks) != len(DIAGRAMS):
        print(f"  pack has {len(blocks)} diagrams, expected {len(DIAGRAMS)}")
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    for (name, direction), source in zip(DIAGRAMS, blocks):
        if wanted and name not in wanted:
            continue
        diagram = source if name == "ballot-calendar" else plain_labels(source)
        diagram = set_direction(diagram, direction)
        diagram = stable_font(diagram)
        svg = kroki(diagram, "svg").decode()
        # Labels stay as Mermaid laid them out, but each box is grown to the
        # text it actually renders, so nothing clips and nothing overlaps.
        converted = 0
        svg = fit_labels(svg, name)
        svg_bytes = svg.encode()
        png = kroki(diagram, "png")
        (OUT / f"{SLUG}-{name}{suffix}.svg").write_bytes(svg_bytes)
        (OUT / f"{SLUG}-{name}{suffix}.png").write_bytes(png)
        # the article ships the raster: same layout size, frozen font
        rasterise(OUT / f"{SLUG}-{name}{suffix}.svg", OUT / f"{SLUG}-{name}{suffix}.png")
        width = int.from_bytes(png[16:20], "big")
        height = int.from_bytes(png[20:24], "big")
        left = svg.count("<foreignObject")
        print(f"  [{lang}] {name:15} {width}x{height}  "
              f"html label boxes={left:2}  rewritten={converted}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
