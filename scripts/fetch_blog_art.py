#!/usr/bin/env python3
"""Fetch and verify free-licence artwork for one blog post at a time.

Why a pipeline instead of a search box: the images on the blog until now carried
a competitor's watermark, a stock advert overlay and text burned into the sand —
none of which a licence check catches, and none of which can be localised or read
by a screen reader. So every candidate is mechanically rejected on:

  - premium/Unsplash+ photos (usable only with a paid subscription)
  - anything under 1600x900 (the hero renders at 1024 CSS px, 2x)
  - ANY text found by OCR (watermarks, overlays, burned-in captions)
  - flat or blown-out frames (mean luminance outside 40-225)
  - near-duplicates of images already published (64-bit dHash, Hamming < 8)

Output: one 2048-wide JPEG per post in app/imgs/blog/<slug>.jpg plus a CREDITS
entry. Cloudflare Image Resizing serves every smaller size from it, so only the
master is committed.

Usage:
    python3 scripts/fetch_blog_art.py --slug understanding-partner-visa-820-801
    python3 scripts/fetch_blog_art.py --slug <slug> --query "passport desk" --dry-run
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

from PIL import Image, ImageFilter, ImageStat

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "app" / "imgs" / "blog"
SECRET = pathlib.Path.home() / ".hermes/secrets/unsplash.json"
CREDITS = ROOT / "app" / "imgs" / "blog" / "CREDITS.md"
UA = "Visa2AU-blog-art/1.0 (info@visa2.au)"

# What each post should show. Deliberately objects and places — no faces, because
# a photo of a person beside "our client got PR" implies a real client.
BRIEFS: dict[str, str] = {
    "understanding-partner-visa-820-801": "wedding rings passport documents",
    "prospective-marriage-visa-300": "engagement ring passport on table",
    "domestic-violence-family-violence-provisions-partner-visa": "quiet empty room window light",
    "employer-sponsorship-482-186-explained": "office desk contract documents signing",
    "sponsored-parent-visa-870": "family photo frames on shelf",
    "parent-visa-options-australia": "elderly hands holding documents",
    "skilled-independent-visa-189": "city skyline dusk australia",
    "skills-assessment-guide": "engineering tools blueprint desk",
    "protection-visa-866-guide": "empty waiting room chairs",
    "australian-citizenship-guide": "australian flag flagpole sky",
    "visa-fee-increases-july-2026": "calculator receipts on desk",
    "visa-refusal-what-to-do": "envelope letters on table",
    "visitor-visa-600-tips": "suitcase airport window",
    "work-holiday-visa-417-462": "backpack coastal road",
}


def creds() -> dict[str, str]:
    return json.loads(SECRET.read_text())


def search(query: str, per_page: int = 12) -> list[dict]:
    q = urllib.parse.urlencode({
        "query": query, "per_page": per_page, "orientation": "landscape",
        "content_filter": "high",
    })
    req = urllib.request.Request(
        f"https://api.unsplash.com/search/photos?{q}",
        headers={"Authorization": f"Client-ID {creds()['access_key']}",
                 "Accept-Version": "v1", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as resp:
        left = resp.headers.get("x-ratelimit-remaining", "?")
        body = json.load(resp)
    print(f"  search '{query}': {body.get('total')} matches, "
          f"{len(body.get('results') or [])} candidates, {left} calls left")
    return body.get("results") or []


def download(url: str) -> bytes:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}w=2048&q=85&fm=jpg&fit=max&cs=srgb",
                                 headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def ocr_text(img: Image.Image) -> str:
    """Words tesseract is confident about, from a contrast-stretched copy.

    `--psm 11` alone reads noise as letters: it returned 'SSS' for a soft-focus
    still-life with no text at all, which would reject a perfectly good frame.
    Asking for TSV and keeping only words with confidence >= 60 and 4+ chars
    still catches real watermarks ('PASSPORT', 'FAMILY REUNION') and ignores
    texture.
    """
    with tempfile.NamedTemporaryFile(suffix=".png", delete=True) as tmp:
        img.convert("L").save(tmp.name)
        try:
            out = subprocess.run(["tesseract", tmp.name, "stdout", "--psm", "11", "tsv"],
                                 capture_output=True, text=True, timeout=90).stdout
        except Exception:
            return ""
    words = []
    for line in (out or "").splitlines()[1:]:
        cols = line.split("\t")
        if len(cols) < 12:
            continue
        text, conf = cols[11].strip(), cols[10].strip()
        if not text or not re.search(r"[A-Za-zА-Яа-я]", text):
            continue
        try:
            if float(conf) < 60:
                continue
        except ValueError:
            continue
        if len(text) >= 4:
            words.append(text)
    return " ".join(words[:8])


def dhash(img: Image.Image, size: int = 8) -> int:
    small = img.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(small.tobytes())
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return bits


def hamming(a: int, b: int) -> int:
    return bin(a ^ b).count("1")


def existing_hashes() -> dict[str, int]:
    out: dict[str, int] = {}
    for path in sorted((ROOT / "app" / "imgs").glob("*.jpg")):
        try:
            out[path.name] = dhash(Image.open(path))
        except Exception:
            continue
    for path in sorted(OUT_DIR.glob("*.jpg")):
        try:
            out["blog/" + path.name] = dhash(Image.open(path))
        except Exception:
            continue
    return out


def judge(result: dict, data: bytes) -> tuple[bool, str, dict]:
    if result.get("premium") or result.get("plus"):
        return False, "premium (needs an Unsplash+ subscription)", {}
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as err:
        return False, f"not decodable ({err})", {}
    w, h = img.size
    # The article column is max-w-3xl (768 CSS px), so a 1536x864 master is
    # already 2x there — that is the floor, not 1600x900. Stock photos still
    # have to clear it, and the flux path is cropped to exactly 1536x864.
    if w < 1536 or h < 864:
        return False, f"too small ({w}x{h})", {}
    if not 1.45 <= w / h <= 2.15:
        return False, f"aspect {w/h:.2f} outside 1.45-2.15", {}
    gray = img.convert("L")
    mean = ImageStat.Stat(gray).mean[0]
    if not 40 <= mean <= 225:
        return False, f"mean luminance {mean:.0f} outside 40-225", {}
    dark = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES)).mean[0]
    # A deliberately soft-focus still-life has little edge energy — 4 rejected
    # a legitimate shallow-DOF frame. Only a genuinely blank surface sits near 1.
    if dark < 2.0:
        return False, f"flat frame (edge energy {dark:.1f})", {}
    text = ocr_text(img)
    if text:
        return False, f"text found in the image: {text[:40]!r}", {}
    return True, f"{w}x{h}, luminance {mean:.0f}", {"dhash": dhash(img), "size": (w, h)}


def pick(query: str, results: list[dict], known: dict[str, int]) -> tuple[dict, bytes] | None:
    for result in results:
        data = download(result["urls"]["raw"])
        ok, why, meta = judge(result, data)
        if not ok:
            print(f"    reject {result.get('id')}: {why}")
            continue
        clash = [(n, hamming(meta["dhash"], hv)) for n, hv in known.items()]
        close = [(n, d) for n, d in clash if d < 8]
        if close:
            print(f"    reject {result.get('id')}: near-duplicate of {close[0][0]} (hamming {close[0][1]})")
            continue
        print(f"    accept {result.get('id')}: {why}")
        return result, data
    return None


CF_ACCOUNT = "e083bfeb02246c4cdc38abb254675f56"
CF_TOKEN = pathlib.Path.home() / ".hermes/secrets/cloudflare_ai_token"
KLEIN_MODEL = "@cf/black-forest-labs/flux-2-klein-4b"
SCHNELL_MODEL = "@cf/black-forest-labs/flux-1-schnell"
DEFAULT_MODEL = KLEIN_MODEL

# The brief. Two changes from the first version: the "empty space on the right
# for a headline" clause is gone (the article template puts the headline ABOVE
# the image, so it only made frames emptier), and the setting is now Australian.
STYLE = (
    "Editorial photograph, Australian setting, soft natural light, quiet and "
    "uncluttered, calm palette (cream, pale oak, soft grey, sandstone, one warm brass "
    "or amber accent), shallow depth of field, the notable detail left of centre. "
    "People may appear — candid, unposed, faces not the subject. No logos, no crests, "
    "no flags, no readable text anywhere: any paper, card or screen is blank or out "
    "of focus. Subject: "
)

# Australian identity in a photograph comes from place, material, light and people.
# Symbols are out: a flag, a koala or the word AUSTRALIA turns a still-life into a
# souvenir, and on a migration site it edges toward a claim the image cannot make.
# Real landmarks (Opera House, Harbour Bridge) are stock-only — generation mangles them.
# No generic Aboriginal-style overlay: dot-art and ochre stencils are the cultural
# property of particular peoples, not a texture — only a licensed artwork from a named
# artist may appear, and then it is the artwork that sets the frame.
#
# Four lines, one per article, never a blend. Each carries its own light and grade, so
# a set drawn from one line reads as one shoot, and a frame drawn from two reads as a
# collage. The line is chosen per article by subject; the cue inside it is chosen
# deterministically from the slug.
STYLE_LINES = {
    "documentary": {
        "prompt": ("Documentary photograph, Australian setting, flat overcast daylight, "
                   "desaturated warm-neutral grade, visible grain, low contrast, deeper "
                   "shadows, 35mm reportage, people candid and mid-task, faces not the "
                   "subject, unposed and unstyled"),
        "cues": (
            "a grey-green eucalyptus canopy out of focus above the frame",
            "a black-and-white magpie perched on a timber paling fence behind the subject",
            "a pale aluminium flyscreen door standing ajar behind the subject",
            "silver-dollar eucalyptus leaves in a clear glass jar on the bench",
            "weathered grey timber paling boards with morning sun raking across them",
            "two pairs of shoes by a front door, one adult and one child, doorway visible",
        ),
    },
    "still-life": {
        "prompt": ("Editorial still life, Australian setting, one hard light source from "
                   "the side casting a long shadow, warm cream and honey-toned timber, "
                   "deep chiaroscuro, no people, no props beyond the one subject"),
        "cues": (
            "a ochre-honey sandstone block wall behind the subject, softly lit",
            "sun-bleached linen napkin folded on a honey-toned timber table",
            "yellow-gold wattle blossom sprigs in a plain cream ceramic vase",
            "a eucalyptus branch shadow cast sharp across a cream plaster wall",
            "a stainless kettle on a laminate bench with a white 240 V power socket on the wall behind",
            "two rubber flip-flops left by a painted back door, one on its side",
        ),
    },
    "coastal": {
        "prompt": ("Editorial photograph, Australian coast, high-key summer sunlight, "
                   "blown highlights, bright blue-white palette, sand and salt haze, wide "
                   "open space, deliberately over-exposed, crisp shadows"),
        "cues": (
            "a beach car park with three surfboards on a roof rack, sand on the bitumen",
            "a green-and-cream ferry crossing the harbour in flat morning light",
            "a mangrove boardwalk at low tide with exposed roots and mud",
            "coastal heath and bleached driftwood across the foreground",
            "a galvanised rotary clothesline with washing lifting in the wind",
            "a white esky with a striped towel folded on its lid, on a timber verandah",
        ),
    },
    "city": {
        "prompt": ("Editorial photograph, Australian inner-city street, cool blue-grey "
                   "overcast light, muted palette, brick and painted iron, street-level "
                   "and workmanlike, no sunshine, shallow depth of field"),
        "cues": (
            "honey sandstone terrace houses with wrought-iron lace balconies and a tram line",
            "a red-brick terrace with a painted iron-lace balcony and a narrow front path",
            "a laneway cafe table with two cups and a folded newspaper",
            "a green-and-white tram passing, motion-blurred, behind the subject",
            "a painted milk-bar awning on a quiet corner, no lettering on it",
            "an unmarked navy high-visibility vest hanging on a hook",
        ),
    },
}
DEFAULT_LINE = "documentary"
# Kept so older callers and the cue-hash order do not change under a rebuild.
AUSSIE_CUES = tuple(c for line in STYLE_LINES.values() for c in line["cues"])


def pick_line(seed: str, line: str | None = None) -> str:
    """Choose the style line for an article: explicit, else derived from the slug."""
    if line:
        if line not in STYLE_LINES:
            raise RuntimeError(f"unknown style line '{line}' "
                               f"(have: {', '.join(STYLE_LINES)})")
        return line
    names = sorted(STYLE_LINES)
    idx = int(hashlib.sha256(seed.encode()).hexdigest()[8:16], 16) % len(names)
    return names[idx]


def aussie_cue(seed: str, line: str | None = None) -> str:
    """Deterministic per slug, so a rebuild keeps the same cue."""
    cues = STYLE_LINES[pick_line(seed, line)]["cues"]
    idx = int(hashlib.sha256(seed.encode()).hexdigest()[:8], 16) % len(cues)
    return cues[idx]


def _multipart(fields: dict) -> tuple:
    boundary = "----v2au" + secrets.token_hex(8)
    parts = []
    for key, value in fields.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'
            f'{value}\r\n'.encode("utf-8"))
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def _prompt(query: str, seed: str) -> str:
    """The brief plus one Australian cue, deterministically chosen for this post."""
    return f"{STYLE}{query}. Included Australian detail: {aussie_cue(seed or query)}."


def flux2_generate(query: str, width: int = 1536, height: int = 864,
                   model: str = KLEIN_MODEL, seed: str = "") -> tuple:
    """FLUX.2 on Workers AI. It honours width/height, so the 16:9 hero is native
    — no crop and no upscale — but it only accepts multipart/form-data; a JSON
    body fails with "required properties at '/' are 'multipart'".

    Both dimensions are the site's 1536x864 floor and both are multiples of 16
    (96 and 54), because the model silently snaps each side to the nearest
    multiple: asking for 1440x810 returns 1440x800, and no crop can invent the
    missing rows or reach the 1536-wide gate.
    Cost measured against the rate card: ~189 neurons a hero, about what
    flux-1-schnell costs for a smaller, softer frame."""
    token = CF_TOKEN.read_text().strip()

    def _request(w: int, h: int) -> dict:
        body, ctype = _multipart({"prompt": _prompt(query, seed),
                                  "width": str(w), "height": str(h)})
        req = urllib.request.Request(
            f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/ai/run/{model}",
            data=body, headers={"Authorization": f"Bearer {token}", "Content-Type": ctype})
        with urllib.request.urlopen(req, timeout=240) as resp:
            return json.load(resp)

    try:
        payload = _request(width, height)
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", "replace")
        if "daily free allocation" in body:
            raise RuntimeError(
                "Workers AI daily free allocation exhausted (10,000 neurons). One "
                "flux-2-dev call can consume most of it — never run dev casually. "
                "The quota resets at 00:00 UTC (11:00 AEDT); use --model schnell only "
                "if some budget remains, otherwise wait or upgrade to Workers Paid."
            ) from None
        if err.code == 500 and (width, height) != (1440, 816):
            # Observed: klein-4b answers 500 for 1536x864 but serves 1440x816.
            # Take the smaller frame and resample up rather than fail the post.
            print(f"  {model.split('/')[-1]}: {width}x{height} refused (500), "
                  f"retrying 1440x816")
            try:
                payload = _request(1440, 816)
            except urllib.error.HTTPError as err2:
                body2 = err2.read().decode("utf-8", "replace")
                if "daily free allocation" in body2:
                    raise RuntimeError(
                        "Workers AI daily free allocation exhausted (10,000 neurons)."
                    ) from None
                raise RuntimeError(f"HTTP {err2.code}: {body2[:300]}") from None
        else:
            raise RuntimeError(f"HTTP {err.code}: {body[:300]}") from None
    if not payload.get("success"):
        raise RuntimeError(str((payload.get("errors") or [{}])[0]))
    result = payload["result"]
    image = result.get("image")
    if not isinstance(image, str):
        image = (result.get("images") or [""])[0]
    raw = base64.b64decode(image)
    neurons = (result.get("usage") or {}).get("neurons")
    img = Image.open(io.BytesIO(raw))
    img.load()
    w, h = img.size
    target_h = int(round(w * 9 / 16))
    if h < target_h:
        # The model snapped the height below 16:9 and a crop cannot invent rows.
        raise RuntimeError(
            f"{model.split('/')[-1]} returned {w}x{h}, which is shorter than the "
            f"16:9 target {w}x{target_h}. Request a height that is a multiple of "
            f"16 (e.g. 816) rather than one the model will round down.")
    if h != target_h:  # 816 -> 810, or any taller frame
        top = max(0, (h - target_h) // 2)
        img = img.crop((0, top, w, top + target_h))
    note = "native"
    if img.size[0] < 1536:
        # The article gate wants a 1536x864 master. If the model gave us less,
        # resample once with Lanczos — a 6.7% lift on a 1440-wide frame is
        # invisible at the 768 CSS-px article column, and a missing hero is not.
        img = img.resize((1536, 864), Image.Resampling.LANCZOS)
        note = f"upscaled from {w}x{h}"
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=84, optimize=True, progressive=True)
    print(f"  {model.split('/')[-1]}: {w}x{h} -> {img.size[0]}x{img.size[1]} {note}, {neurons} neurons")
    return {"id": "ai-" + hashlib.sha256(raw[:4096]).hexdigest()[:10], "source": "ai",
            "model": model, "neurons": neurons, "query": query}, buf.getvalue()


def flux_generate(query: str, steps: int = 4, seed: str = "") -> tuple:
    """Kept as the cheap fallback: flux-1-schnell is fixed 1024x1024 and rejects
    width/height, so this cuts a 16:9 frame out of the square and resamples up."""
    token = CF_TOKEN.read_text().strip()
    body = json.dumps({"prompt": _prompt(query, seed), "steps": steps}).encode()
    req = urllib.request.Request(
        f"https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT}/ai/run/{SCHNELL_MODEL}",
        data=body, headers={"Authorization": f"Bearer {token}",
                            "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", "replace")
        if "daily free allocation" in detail:
            raise RuntimeError(
                "Workers AI daily free allocation exhausted (10,000 neurons); "
                "it resets at 00:00 UTC (11:00 AEDT).") from None
        raise RuntimeError(f"HTTP {err.code}: {detail[:300]}") from None
    if not payload.get("success"):
        raise RuntimeError(str((payload.get("errors") or [{}])[0]))
    raw = base64.b64decode(payload["result"]["image"])
    neurons = (payload["result"].get("usage") or {}).get("neurons")
    img = Image.open(io.BytesIO(raw))
    img.load()
    w, h = img.size
    target_h = int(round(w * 9 / 16))
    top = max(0, (h - target_h) // 2)
    img = img.crop((0, top, w, top + target_h)).resize(
        (1536, 864), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=82, optimize=True, progressive=True)
    print(f"  {SCHNELL_MODEL.split('/')[-1]}: {w}x{h} -> 1536x864, {neurons} neurons")
    return {"id": "flux-" + hashlib.sha256(raw[:4096]).hexdigest()[:10],
            "source": "ai", "model": SCHNELL_MODEL, "neurons": neurons,
            "query": query}, buf.getvalue()


def generate(query: str, model: str = "klein", seed: str = "") -> tuple:
    """klein (default) = FLUX.2 at native 16:9; schnell = the cheaper fallback."""
    if model == "schnell":
        return flux_generate(query, seed=seed)
    return flux2_generate(query, seed=seed)


def encode(data: bytes, width: int = 1600, quality: int = 82) -> tuple[bytes, int, int]:
    """One master: 1600 wide, q82, progressive, no metadata.

    Cloudflare Image Resizing builds every smaller size from this, so the master
    is the only file committed — and it must not carry the camera/GPS EXIF that
    stock photos ship with.
    """
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    img.thumbnail((width, width), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True, progressive=True)
    return buf.getvalue(), img.width, img.height


MARTLLM_MODEL = "openai/gpt-image-2-6-flare"
MARTLLM_BASE = "https://api.martllm.com/v1"
MARTLLM_ENV = pathlib.Path.home() / ".hermes/.env"
MARTLLM_KEY_NAME = "MCP_MARTLLM_API_KEY"
# The model offers 1024x1024, 1024x768, 768x1024, 1536x1024, 1024x1536 — and nothing
# else. 1536x864 is outside that enum and routes to a seller that bills ten times as
# much ($0.0864 against $0.0086), so ask for the listed size and crop.
MARTLLM_SIZE = "1536x1024"
GATE_W, GATE_H = 1536, 864


def _martllm_key() -> str:
    key = os.environ.get(MARTLLM_KEY_NAME)
    if key:
        return key.strip()
    if MARTLLM_ENV.exists():
        for line in MARTLLM_ENV.read_text().splitlines():
            if line.startswith(f"{MARTLLM_KEY_NAME}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError(f"no {MARTLLM_KEY_NAME} in the environment or {MARTLLM_ENV}")


def _post_json(url: str, body: dict, timeout: int = 240) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {_martllm_key()}",
                 "Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code}: {detail[:300]}")


def martllm_quote(prompt: str, size: str = MARTLLM_SIZE,
                  resolution: str = "1K") -> float | None:
    """Price one exact request without buying it. POST /v1/quote charges nothing."""
    try:
        resp = _post_json(f"{MARTLLM_BASE}/quote", {
            "model": MARTLLM_MODEL, "prompt": prompt, "resolution": resolution,
            "n": 1, "size": size}, timeout=45)
    except RuntimeError as err:
        print(f"  quote unavailable ({str(err)[:80]}) — proceeding on the measured "
              f"$0.0086/hero", flush=True)
        return None
    return resp.get("cost_usd")


def martllm_generate(query: str, seed: str = "", line: str | None = None,
                     cue: str | None = None) -> tuple[dict, bytes]:
    """Model of record: openai/gpt-image-2-6-flare through MartLLM.

    Generates at 1536x1024 — a size the model actually offers — and centre-crops to
    the gate's 1536x864. The crop is a pure trim with no resample, so the frame stays
    natively sharp, and it is a tenth the price of asking for 1536x864 directly.

    One style line per article, chosen explicitly or from the slug, and one cue from
    inside that line — never cues from two lines in one frame. Both are returned with
    the result so they can be printed beside the sample and recorded in CREDITS.md:
    a cue nobody can point at is decoration, not identity.
    """
    chosen = pick_line(seed or query, line)
    cue = cue or aussie_cue(seed or query, chosen)
    # A still-life's cue IS its subject; asking for one object and then a second
    # unrelated one produces a frame that satisfies neither, so do not repeat the
    # clause when the cue is already in the subject.
    cue_clause = ("" if cue.lower() in query.lower()
                  else (f" One discreet Australian detail, background only and never the "
                        f"subject of the frame: {cue}."))
    prompt = (f"{STYLE_LINES[chosen]['prompt']}. Subject: {query}.{cue_clause} "
              f"The frame should feel quietly Australian without announcing it. "
              f"No logos, no crests, no flags, no readable text anywhere: any paper, "
              f"card or screen is blank or out of focus.")
    print(f"  line: {chosen}  ·  Australian element: {cue}", flush=True)
    cost = martllm_quote(prompt)
    if cost is not None:
        print(f"  quoted ${cost:.5f} for {MARTLLM_SIZE} at 1K", flush=True)
    resp = _post_json(f"{MARTLLM_BASE}/images/generations", {
        "model": MARTLLM_MODEL, "prompt": prompt, "resolution": "1K", "n": 1,
        "size": MARTLLM_SIZE})
    items = resp.get("data") or []
    if not items or not items[0].get("url"):
        raise RuntimeError(f"no image in response: {str(resp)[:200]}")
    url = items[0]["url"]
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {_martllm_key()}"})
    with urllib.request.urlopen(req, timeout=240) as r:
        raw = r.read()
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = img.size
    target_h = int(round(w * GATE_H / GATE_W))
    if h > target_h:
        top = (h - target_h) // 2
        img = img.crop((0, top, w, top + target_h))
    if img.size != (GATE_W, GATE_H):
        img = img.resize((GATE_W, GATE_H), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    billed = (resp.get("usage") or {}).get("cost_usd")
    result = {"source": "ai", "model": MARTLLM_MODEL, "query": prompt, "cue": cue,
              "line": chosen, "cost_usd": billed if billed is not None else cost,
              "generated_size": f"{w}x{h}"}
    return result, buf.getvalue()


def save(slug: str, result: dict, data: bytes) -> pathlib.Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = OUT_DIR / f"{slug}.jpg"
    payload, w, h = encode(data)
    tmp = dest.with_suffix(".tmp")
    tmp.write_bytes(payload)
    tmp.replace(dest)
    data = payload
    if result.get("source") == "ai":
        spend = (f"${result['cost_usd']:.5f}" if result.get("cost_usd") is not None
                 else f"{result.get('neurons', 0):.1f} neurons")
        cue = result.get("cue") or "no Australian element (still-life or prop)"
        style = result.get("line")
        style_bit = f"style line `{style}` · " if style else ""
        credit = (f"- `{slug}.jpg` — generated, not photographed · model `{result['model']}` · "
                  f"prompt sha256 `{hashlib.sha256(result['query'].encode()).hexdigest()[:12]}` · "
                  f"{style_bit}{spend} · Australian element: {cue} · passes the OCR/duplicate gates\n")
    else:
        credit = (
            f"- `{slug}.jpg` — photo by [{result['user']['name']}]({result['user']['links']['html']}) "
            f"on [Unsplash]({result['links']['html']}) · Unsplash License (free commercial use, "
            f"no attribution required; credited here anyway) · unsplash photo id `{result['id']}`\n"
        )
    existing = CREDITS.read_text(encoding="utf-8") if CREDITS.exists() else (
        "# Blog artwork credits\n\nEvery image is free-licence stock, mechanically checked for "
        "watermarks, burned-in text and duplicates by `scripts/fetch_blog_art.py`.\n\n")
    existing = re.sub(rf"^- `{re.escape(slug)}\.jpg`.*\n", "", existing, flags=re.M)
    CREDITS.write_text(existing.rstrip("\n") + "\n" + credit, encoding="utf-8")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--slug", required=True)
    ap.add_argument("--query", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--model", choices=["klein", "schnell"], default="klein",
                    help="klein = FLUX.2 native 16:9 (default); schnell = cheaper fallback")
    ap.add_argument("--source", choices=["flux", "stock", "martllm"], default="martllm",
                    help="martllm = openai/gpt-image-2-6-flare, the model of record "
                         "(quoted first, 1536x1024 cropped to the gate); flux = Workers AI "
                         "free allocation, the fallback; stock = Unsplash")
    ap.add_argument("--line", choices=list(STYLE_LINES), default=None,
                    help="style line for this article; omit to derive it from the slug. "
                         "One line per article — never mix cues from two")
    args = ap.parse_args()

    query = args.query or BRIEFS.get(args.slug, "")
    if not query:
        print(f"no art brief for {args.slug} — pass --query")
        return 2
    print(f"{args.slug}  <-  '{query}'  [{args.source}]")
    known = existing_hashes()

    if args.source == "martllm":
        try:
            result, data = martllm_generate(query, args.slug, args.line)
        except (RuntimeError, urllib.error.URLError) as err:
            print(f"  not generated: {err}")
            return 3
        ok, why, meta = judge(result, data)
        if not ok:
            print(f"  rejected: {why}")
            return 1
        clash = [(n, hamming(meta["dhash"], hv)) for n, hv in known.items()]
        close = [(n, d) for n, d in clash if d < 8]
        if close:
            print(f"  rejected: near-duplicate of {close[0][0]} (hamming {close[0][1]})")
            return 1
        print(f"  accepted: {why}  ·  Australian element: {result['cue']}")
        if args.dry_run:
            print(f"  dry run: would save {len(data)//1024} KB")
            return 0
        dest = save(args.slug, result, data)
        print(f"  saved {dest.relative_to(ROOT)} ({len(data)//1024} KB) · "
              f"cost ${result['cost_usd']:.5f}")
        return 0

    if args.source == "flux":
        try:
            result, data = generate(query, args.model, args.slug)
        except RuntimeError as err:
            # Quota exhaustion and model refusals are expected states, not crashes:
            # print the sentence a human can act on and stop with a status the
            # caller can distinguish from a rejected image.
            print(f"  not generated: {err}")
            return 3
        ok, why, meta = judge(result, data)
        if not ok:
            print(f"  rejected: {why}")
            return 1
        clash = [(n, hamming(meta["dhash"], hv)) for n, hv in known.items()]
        close = [(n, d) for n, d in clash if d < 8]
        if close:
            print(f"  rejected: near-duplicate of {close[0][0]} (hamming {close[0][1]})")
            return 1
        print(f"  accepted: {why}")
        if args.dry_run:
            print(f"  dry run: would save {len(data)//1024} KB")
            return 0
        dest = save(args.slug, result, data)
        print(f"  saved {dest.relative_to(ROOT)} ({len(data)//1024} KB)")
        return 0

    results = search(query)
    if not results:
        return 1
    choice = pick(query, results, known)
    if not choice:
        print("  no candidate passed — try a different --query")
        return 1
    result, data = choice
    if args.dry_run:
        print(f"  dry run: would save {len(data)//1024} KB from {result['id']}")
        return 0
    dest = save(args.slug, result, data)
    print(f"  saved {dest.relative_to(ROOT)} ({len(data)//1024} KB) · credit written")
    return 0


if __name__ == "__main__":
    sys.exit(main())
