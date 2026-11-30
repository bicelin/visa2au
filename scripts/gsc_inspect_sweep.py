#!/usr/bin/env python3
"""URL Inspection sweep: per-URL index verdicts, bucketed by locale.

The Coverage screen reports one count per bucket over current AND legacy URLs, so it
cannot say which of your sitemap pages Google is ignoring. This asks Google per URL.

Cost: one inspection per URL against a daily quota, so it reads the live sitemap and
reports a delta against the previous run rather than a snapshot.

Usage: gsc_inspect_sweep.py [--limit N] [--only-ru] [--csv PATH]
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures as cf
import csv
import json
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).parent))

SA = pathlib.Path.home() / ".hermes/secrets/gsc-service-account.json"
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"


def token() -> str:
    """Sign the service-account assertion directly — no google-auth on this machine."""
    import base64
    import datetime as dt

    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    sa = json.loads(SA.read_text())
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = b64(json.dumps({"iss": sa["client_email"], "scope": SCOPE,
                            "aud": TOKEN_URL, "iat": now, "exp": now + 3600}).encode())
    key = serialization.load_pem_private_key(sa["private_key"].encode(), password=None)
    sig = key.sign(f"{head}.{claim}".encode(), padding.PKCS1v15(), hashes.SHA256())
    body = urllib.parse.urlencode({
        "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
        "assertion": f"{head}.{claim}.{b64(sig)}"}).encode()
    req = urllib.request.Request(
        TOKEN_URL, data=body, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=45) as r:
        return json.loads(r.read())["access_token"]

SITE = "sc-domain:visa2.au"
INSPECT = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
UA = {"User-Agent": "Mozilla/5.0 (compatible; v2au-audit)"}
PREV = pathlib.Path.home() / ".hermes/state/gsc-inspect-prev.json"


def sitemap_urls() -> list[str]:
    req = urllib.request.Request("https://visa2.au/sitemap.xml", headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode("utf-8", "replace")
    import re
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", body)


def inspect(url: str, access: str) -> dict:
    payload = {"inspectionUrl": url, "siteUrl": SITE, "languageCode": "en-AU"}
    req = urllib.request.Request(
        INSPECT, data=json.dumps(payload).encode(), method="POST",
        headers={"Authorization": f"Bearer {access}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"url": url, "verdict": f"HTTP {e.code}", "coverage": "", "crawl": ""}
    idx = (res.get("inspectionResult") or {}).get("indexStatusResult") or {}
    return {
        "url": url,
        "verdict": idx.get("verdict", "?"),
        "coverage": idx.get("coverageState", "?"),
        "crawl": (idx.get("lastCrawlTime") or "")[:10],
        "canonical": idx.get("googleCanonical", ""),
    }


def locale_of(url: str) -> str:
    p = urllib.parse.urlparse(url).path
    if p.startswith("/ru/"):
        return "ru"
    if p.startswith("/fr/"):
        return "fr"
    return "en"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only-ru", action="store_true")
    ap.add_argument("--csv", default=None)
    a = ap.parse_args()

    urls = sitemap_urls()
    if a.only_ru:
        urls = [u for u in urls if locale_of(u) == "ru"]
    if a.limit:
        urls = urls[:a.limit]
    print(f"inspecting {len(urls)} URLs…", flush=True)
    access = token()
    rows = []
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for r in ex.map(lambda u: inspect(u, access), urls):
            rows.append(r)

    by_bucket = collections.Counter(r["coverage"] for r in rows)
    print("\n=== verdict by coverageState ===")
    for bucket, n in by_bucket.most_common():
        print(f"   {n:>4}  {bucket}")

    print("\n=== by locale × bucket ===")
    matrix = collections.defaultdict(collections.Counter)
    for r in rows:
        matrix[locale_of(r["url"])][r["coverage"]] += 1
    for loc in sorted(matrix):
        print(f"  [{loc}]")
        for bucket, n in matrix[loc].most_common():
            print(f"      {n:>4}  {bucket}")

    problem = [r for r in rows if "indexed" not in r["coverage"].lower()
               or "not indexed" in r["coverage"].lower()]
    if problem:
        print(f"\n=== not indexed ({len(problem)}), newest crawl first ===")
        for r in sorted(problem, key=lambda r: r["crawl"], reverse=True)[:40]:
            print(f"   {r['crawl'] or 'never':>10}  {r['coverage']:<42} "
                  f"{r['url'].replace('https://visa2.au', '')}")

    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=["url", "verdict", "coverage", "crawl", "canonical"])
            w.writeheader()
            w.writerows(rows)
        print(f"\nwritten: {a.csv}")

    # delta against the previous sweep
    current = {r["url"]: r["coverage"] for r in rows}
    if PREV.exists():
        prev = json.loads(PREV.read_text())
        gained = [u for u, c in current.items()
                  if "indexed" in c.lower() and "not indexed" not in c.lower()
                  and prev.get(u) and "not indexed" in prev[u].lower()]
        lost = [u for u, c in current.items()
                if "not indexed" in c.lower()
                and prev.get(u) and "not indexed" not in prev[u].lower()]
        print(f"\ndelta vs previous run: +{len(gained)} newly indexed, -{len(lost)} dropped")
        for u in lost[:10]:
            print(f"   dropped: {u.replace('https://visa2.au', '')}")
    PREV.parent.mkdir(parents=True, exist_ok=True)
    PREV.write_text(json.dumps(current, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())