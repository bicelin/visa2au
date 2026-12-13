#!/usr/bin/env python3
"""Repair meta descriptions that were cut mid-word at 156 characters.

The truncations date from the original page import: the meta string was clipped
and an ellipsis appended, while the visible page kept the whole sentence. Google
shows the clipped text verbatim, so the snippet reads as broken ("ties to home,
funds, …").

This rebuilds each description from the page's own visible lead text, then trims
to <=155 characters at a WORD boundary and ends on a full stop. Idempotent: pages
whose description is already clean are left untouched.

Usage:  python3 scripts/fix_meta_descriptions.py [--check]
"""
from __future__ import annotations

import argparse
import html
import pathlib
import re
import sys

APP = pathlib.Path("app")
LIMIT = 155


def visible_lead(t: str, prefix: str) -> str | None:
    """Recover the full sentence the clipped description came from.

    The truncation kept the start intact, so the paragraph that begins with that
    exact prefix IS the source paragraph. Matching on it is deterministic and
    cannot pick up a card blurb or the footer CTA.
    """
    key = re.sub(r"\s+", " ", prefix).strip().rstrip("…").strip()
    # use a distinctive slice: the first 60 chars are unambiguous
    key = key[:60]
    body = t.split("</header>", 1)[-1]
    for m in re.finditer(r"<p(?:\s[^>]*)?>(.*?)</p>", body, re.S):
        txt = re.sub(r"<[^>]+>", "", m.group(1))
        txt = html.unescape(txt).strip()
        txt = re.sub(r"\s+", " ", txt)
        if txt.startswith(key):
            return txt
    # fallback: some pages wrap the lead in <div>/<li> or split it across inline tags,
    # so search the whole body text for the prefix instead of paragraph by paragraph
    body = re.sub(r"<script.*?</script>", " ", body, flags=re.S)
    flat = re.sub(r"<[^>]+>", " ", body)
    flat = html.unescape(re.sub(r"\s+", " ", flat))
    i = flat.find(key)
    if i < 0:
        # the description may predate an edit to the sentence, so match on the
        # first few words instead of the whole 60-char slice
        opener = " ".join(key.split()[:4])
        i = flat.find(opener)
    if i >= 0:
        tail = flat[i:]
        end = re.search(r"[.!?](?:\s|$)", tail)
        if end:
            return tail[: end.end()].strip()
        return tail[:400].strip()
    return None


def trim_to_sentence(text: str, limit: int = LIMIT) -> str:
    """Trim to <=limit chars at a SENTENCE boundary; never leave a dangling fragment."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit and text.endswith((".", "!", "?")):
        return text
    # 1. prefer the longest complete sentence run that fits
    parts = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for s in parts:
        cand = (out + " " + s).strip() if out else s
        cand = re.sub(r"\s+", " ", cand)
        if len(cand) <= limit and cand.count("(") == cand.count(")"):
            if cand.endswith((".", "!", "?")):
                out = cand
        else:
            break
    if out and len(out) <= limit:
        return out.rstrip()
    # 2. no whole sentence fits: trim by clause on a comma/dash boundary first,
    #    because "…funding their trip with short-term work" beats a word cut
    cut = text[:limit]
    for sep in (" — ", ", ", " – ", " with ", " including "):
        i = cut.rfind(sep)
        if i > limit * 0.5:
            cand = cut[:i].rstrip(" ,;:—-") + "."
            if acceptable(cand):
                return cand
    # 2b. the clause cut can leave a verbless tail ("the partner of an Australian
    #     citizen."); prefer the LAST comma that still yields a complete clause
    for sep in (", ", " — ", " – ", " and "):
        for i in [m.start() for m in re.finditer(re.escape(sep), cut)][::-1]:
            if i <= limit * 0.45:
                break
            cand = cut[:i].rstrip(" ,;:—-") + "."
            if acceptable(cand) and not re.search(
                    r"\b(of|to|for|with|by|from|in|on)\s+\w+\.$", cand):
                return cand
    # 3. last resort: word boundary, dropping a dangling tail
    cut = cut[: cut.rfind(" ")].rstrip(" ,;:—-")
    words = cut.split(" ")
    dangling = {"and", "or", "with", "for", "to", "the", "a", "an", "by", "of",
                "in", "on", "via", "but", "that", "which", "where", "when",
                "including", "e.g", "e.g.", "i.e", "i.e.", "such", "as",
                "de", "des", "du", "et", "ou", "avec", "pour",
                "les", "la", "le", "sur", "dans", "и", "или", "с", "для", "в", "на"}
    # drop a trailing fragment that reads as broken, and a trailing open bracket,
    # dash or numeric range ("21–28") that promises a continuation
    while len(words) > 6:
        last = words[-1].lower().strip(",.;:—-")
        if last in dangling or last.endswith(("(", "—", "–", "-", "/")):
            words.pop()
            continue
        if re.fullmatch(r"\d+[–-]?\d*", last) and len(words) > 7:
            words.pop()
            continue
        break
    # 3. last resort: trim by clause on a comma/dash boundary, then close
    cut = text[:limit]
    for sep in (" — ", ", ", " – "):
        i = cut.rfind(sep)
        if i > limit * 0.5:
            cand = cut[:i].rstrip(" ,;:—-") + "."
            if acceptable(cand):
                return cand
    return " ".join(cut[: cut.rfind(" ")].split(" ")).rstrip(" ,;:—-") + "."


def clean(d: str) -> bool:
    return not (len(d) >= 150 and d.rstrip().endswith("…"))


# a description ending on one of these reads unfinished to someone skimming a SERP
BAD_ENDINGS = {
    "e.g", "e.g.", "i.e", "i.e.", "etc", "etc.", "including", "and", "or", "with",
    "for", "to", "of", "in", "on", "by", "as", "such", "often", "typically",
    "de", "des", "du", "et", "ou", "avec", "pour", "les", "la", "le", "sur", "dans",
    "и", "или", "с", "для", "в", "на",
}


def acceptable(s: str) -> bool:
    if not s or len(s) > LIMIT or not s.endswith((".", "!", "?")):
        return False
    if s.endswith(("…", "(", "—", "–", "/")):
        return False
    last = s.rstrip(". !?").split(" ")[-1].lower().strip(",;:—-")
    if last in BAD_ENDINGS:
        return False
    if last.endswith("(") or last == "e.g" or re.search(r"\([a-z]\.?$", s.rstrip(". ")):
        return False
    if re.fullmatch(r"\d+[–-]?\d*", last):      # "often 21–28" promises a continuation
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()

    fixed, skipped, failed = [], [], []
    for p in sorted(APP.rglob("*.html")):
        t = p.read_text(errors="ignore")
        m = re.search(r'<meta name="description" content="([^"]*)"', t)
        if not m:
            continue
        old = m.group(1)
        if clean(old):
            skipped.append(p)
            continue
        lead = visible_lead(t, old)
        if not lead:
            failed.append((p, "no lead paragraph found"))
            continue
        new = trim_to_sentence(lead)
        if not acceptable(new):
            # walking back to an earlier sentence boundary almost always recovers a
            # clean close; only if that also fails do we report the page
            parts = re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", lead).strip())
            for n in range(len(parts) - 1, 0, -1):
                cand = " ".join(parts[:n]).strip()
                if acceptable(cand):
                    new = cand
                    break
        if not acceptable(new):
            failed.append((p, f"no clean trim (tried to {len(new)} chars)"))
            continue
        if a.check:
            fixed.append((p, old, new))
            continue
        t2 = t.replace(f'<meta name="description" content="{old}"',
                       f'<meta name="description" content="{new}"', 1)
        og = re.search(r'<meta property="og:description" content="([^"]*)"', t2)
        if og and og.group(1) == old:
            t2 = t2.replace(f'<meta property="og:description" content="{old}"',
                            f'<meta property="og:description" content="{new}"', 1)
        p.write_text(t2, encoding="utf-8")
        fixed.append((p, old, new))

    label = "WOULD FIX" if a.check else "FIXED"
    for p, old, new in fixed:
        print(f"\n{label} {p}  ({len(old)} -> {len(new)} chars)")
        print(f"   old: …{old[-60:]}")
        print(f"   new: {new}")
    for p, why in failed:
        print(f"\nSKIP  {p}: {why}")
    print(f"\n{label}: {len(fixed)} | already clean: {len(skipped)} | skipped: {len(failed)}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
