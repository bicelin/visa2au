# Handoff — Visa2AU homepage rebuild (staging)

**Prepared:** 6 Dec 2026 · **Repo:** `github.com/bicelin/visa2au` · **Branch:** `main` · **HEAD:** `a5e1014`

A working staging homepage exists at **https://staging.visa2.au/home-v2**. It is `noindex,nofollow` and excluded from the sitemap. Production (`app/index.html`) is **untouched** and must stay untouched until the final gate.

---

## 1. Mission

Turn the staging concept page into a page that is coherent end to end, accurate in every claim, and consistent with the rest of the site — **then** decide about production. The current staging page is the most accurate page on the site; the other 165 are not. Closing that gap is the job.

**Do not** treat this as a visual redesign. The design language is settled. The remaining work is correctness, propagation, and two structural sections.

---

## 2. Non-negotiables

1. **Never edit `app/index.html` or anything outside `app/home-v2*.html` without explicit instruction.** Staging only.
2. **Keep `noindex,nofollow`** on `home-v2`, `home-v2-a`, `home-v2-b`, `home-v2-c`. Do not add them to `sitemap.xml`.
3. **Every published fee must come from `scripts/fees_data.py`.** It is the single source of truth for `/pricing` and the partner pillar. Never type a fee from memory.
4. **Never publish a success percentage.** No `99.8%`, no derived rate. See §6.
5. **Service languages are English, Russian, Filipino.** French exists only as a translated page (`/fr/`), never as a delivered service.
6. **MARN 0534230 (N. Arens) and 2418663 (S. Vinnichenko).** Do not alter, reorder, or invent.
7. **Registered office is North Sydney. Main working office is Melbourne, city only** — the client has explicitly declined to publish a Melbourne street address. Do not add one.
8. Run `scripts/check_seo_invariants.py` before every commit. It must report `OK: 166 pages, canonicals/hreflang/sitemap consistent`.

---

## 3. Where things live

| Item | Path / URL |
|---|---|
| Staging page (primary) | https://staging.visa2.au/home-v2 |
| Variant pages (keep live, for comparison) | `/home-v2-a`, `/home-v2-b`, `/home-v2-c` |
| Working file | `app/home-v2.html` |
| Hero images | `app/imgs/hero-v2-a-sydney-summer.jpg`, `hero-v2-b-melbourne-summer.jpg`, `hero-v2-c-letter-summer.jpg` |
| Hero assignment map | `app/data/hero-imagery.json` |
| Fee source of truth | `scripts/fees_data.py` |
| Brandbook (OneDrive) | `…/Design/Brandbook/md/12-hero-imagery.md` |
| Brand assets | `…/Design/Brandbook/assets/photos/hero/` |

The page is a single hand-written HTML file with inline `<style>` blocks and inline `<script>` blocks. There is **no Tailwind build step** — see pitfall 4.

---

## 4. Already done and verified

Verified against the live server, not the local file: HTTP 200, 189,337 bytes, `OVERFLOW=0px` at 1440 and 390.

- Hero: Sydney ferry photograph, headline *“Australia isn’t a dream. It’s a decision. And a plan.”*
- Seam section rewritten to *“A decision needs a plan. A plan needs evidence.”* (was real-estate voice).
- **§3 “Three ways in. One method.”** — three outcome cards (Work here permanently / Bring your family / Hire the person you need) plus one “Other pathways” row. Replaced six equal tiles.
- **§4 “Start with the one that fits.”** — four visa cards in a grid. Carousel and “drag or scroll” removed.
- Cursor-reactive isometric lattice behind §4 (`#hairline`, ~140 generated strokes).
- Closing band: two columns, headline *“Make the decision. We’ll build the plan.”* beside the letter photograph (image C).
- Duplicate blog cards removed (they repeated the hero Visa Desk rail).
- Middle triptych panel rewritten: *“First day at work.”*
- Office labels: top bar `Registered office · Level 17…`, footer `Main office: Melbourne` + registered office.
- Removed from this page only: `99.8%`, French service claim, “knows every pathway”, the duplicated numbers band, a duplicate `<main id="main">`.

**Not** done: site-wide propagation, Melbourne page hero, voice-band rewrite, production cutover.

---

## 5. Remaining scope, in order

### 5.1 Propagate the claim cleanup (highest value, mechanical)

Nine files still publish `99.8% success`:

```
app/index.html            app/team.html
app/home-v2-a.html        app/home-v2-b.html        app/home-v2-c.html
app/migration-agent-sydney.html
app/migration-agent-melbourne.html
app/migration-agent-brisbane.html
app/migration-agent-cairns.html
```

Four still publish `in English, Russian, French and 24 other languages`:

```
app/index.html  app/home-v2-a.html  app/home-v2-b.html  app/home-v2-c.html
```

**Fix pattern used on `home-v2` (copy it exactly):**

- Schema `description`: remove `and a 99.8% success rate`, keep `with 2,000+ cases since 2024`.
- FAQ answer: replace
  `our 99.8% success rate across 2,000+ cases reflects rigorous screening before we lodge.`
  with
  `we screen every case before lodgement, and we tell you when an application is not ready.`
- Language claim → `in English, Russian and Filipino`, and drop `and 24 other languages` (unverified).

Also fix the visible numbers band wherever `data-count="99.8"` appears — the band is redundant with the hero trust strip and should be deleted, not renumbered.

**Acceptance:** `grep -rn "99.8" app --include=*.html` returns nothing; same for `French and 24 other languages`.

### 5.2 Office labels across 165 pages

Every page carries the address in three places: utility bar, footer, and JSON-LD `PostalAddress`.

- Utility bar → `Registered office · Level 17, 1 Denison Street, North Sydney NSW 2060`
- Footer → `Main office: Melbourne` then `Registered office: Level 17, 1 Denison Street, North Sydney NSW 2060`
- JSON-LD → keep North Sydney as `address` (it is the legal address). Optionally add a second `location`, but **no Melbourne street address**.

**Do not** run a blind `sed` across 165 files. The markup differs between page templates (Astro-era pages, generated locale pages, blog). Script it, then diff a sample of five pages before committing.

**Acceptance:** no page shows a bare North Sydney address without the `Registered office` label; `check_seo_invariants.py` still OK.

### 5.3 Add hero B to the Melbourne page

`app/migration-agent-melbourne.html` is text-only — it has **no photographic hero**. Adding one is a layout decision, not an image swap: match the existing H1 and CTA, then place `hero-v2-b-melbourne-summer.jpg` as a band.

Do the same for `migration-agent-sydney.html` with image A so the two city pages stay siblings. If you only change one, the pair looks broken.

**Acceptance:** both city pages have a hero band, both still pass the probe at 390 and 1440, and the pages remain indexable (they are live SEO pages — do **not** add noindex).

### 5.4 Rewrite the voice-assistant band (§5)

Only factual fixes are applied. The copy still reads as a gadget pitch. Rewrite so it answers “what do I do next”, not “look, a voice bot”. Keep the disclaimer verbatim — it is a compliance statement:

> General guidance only — the assistant is not a migration agent and cannot provide immigration advice. For advice on your circumstances, book a consultation with our registered agents.

**Acceptance:** no capability overclaim; languages line reads English, Russian, Filipino.

### 5.5 Production cutover (gate, not a task)

Only after 5.1–5.4. `index.html` currently has the old hero, the old claims, and a duplicate `<main id="main">`. Cutover means porting the hero + sections into `index.html`, preserving its canonical/OG/schema, then re-running the invariants and the sitemap build.

---

## 6. Copy rules

- **Voice:** decision → plan → evidence. Plain, specific, no adjectives doing the work of facts.
- **Banned:** “dream home”, “first morning in the place you love”, “journey”, “vision”, “seamless”, “unlock”, “your chapter”. These are real-estate or SaaS register.
- **Numbers:** only what can be defended. `2,000+ cases`, `5.0 ★ Google`, `20+ years` (practitioner experience), `EN · RU · PH`. Company founded 2024 is a separate, legitimate claim — do not reconcile it with “20+ years”.
- **Fees:** from `fees_data.py` only. `itemised at engagement` is an existing published convention for 482/186/407/417-462 — keep it or change it site-wide, never on one card.
- **Legal:** “Only the Department of Home Affairs decides applications” stays. Never imply an outcome guarantee.

---

## 7. Skills and tools

### Hermes skills to load first

| Skill | Why |
|---|---|
| `visa2au-homepage-design` | The design system, hero rules, tone, section inventory |
| `visa2au-website-ops` | Repo layout, deploy path, CSP hashing, probe script, deploy verification |
| `visa2au-blog-articles` | Only if touching Visa Desk or blog cards |
| `visa2au-brand-and-signatures` | Only if touching brand assets |

### Reference repos the client supplied (use where they earn their place)

| Repo | What it gives | How it was used here |
|---|---|---|
| `lucasmarkes/hairline` | Cursor-reactive isometric line art | Reimplemented as ~4 KB of generated SVG + 10 lines of pointer JS. No dependency. |
| `sergiobanos/generate-icons` | Purpose-drawn icon sets | The three door icons are a single hand-drawn set, 1.4 stroke, shared badge. |
| `transitions.dev` | Motion and interaction library | Used as a discipline, not a library: one easing pair (`cubic-bezier(.22,1,.36,1)` / `.34,1.4,.64,1`) applied to every card, arrow and underline. All disabled under `prefers-reduced-motion`. |
| `antfu/img-auto-parallax` | On-device photo depth | Already present in the triptych as `data-parallax="0.14"`; do not duplicate it. |
| `scrolltide/ai-studio-skill`, `oil-oil/oil-motion` | Scroll choreography | Considered and **rejected** for this page: the page already has particle fields and parallax. More motion would read as noise for a legal practice. |
| `mocasus/unprompted`, `ethanplusai/designtaste` | Layout discipline, art direction | Used to justify three doors instead of six, four cards instead of ten, and deleting the duplicate blog block. |

**Rule:** do not add an npm dependency to this static site. Port the technique into inline CSS/JS and re-hash the CSP.

---

## 8. Build and verify

```bash
cd /Users/sergey/Projects/kimi/workspace/astra-v13

# 1. If you added or edited ANY inline <script> or on* handler:
python3 scripts/update_csp_hashes.py

# 2. Always:
python3 scripts/check_seo_invariants.py
python3 scripts/build_sitemap.py

# 3. Layout probe (real device emulation, reports overflow)
export PATH="/opt/homebrew/opt/node@22/bin:$PATH"
CDP_BASE="http://127.0.0.1:8788" \
  node ~/.hermes/skills/devops/visa2au-website-ops/scripts/cdp_page_probe.mjs /home-v2.html 1440 out.png
CDP_BASE="http://127.0.0.1:8788" \
  node ~/.hermes/skills/devops/visa2au-website-ops/scripts/cdp_page_probe.mjs /home-v2.html 390 out.png mobile
# Expected: OVERFLOW=0px at both widths with no overflowing elements

# 4. Serve locally
python3 -m http.server 8788 --directory app

# 5. Commit ONLY the files you touched, then verify the DEPLOYED page:
git add app/home-v2.html
git commit -m "…"
git push origin main
sleep 55
curl -sL https://staging.visa2.au/home-v2 -o /tmp/page.html -w "%{http_code} %{size_download}\n"
grep -c "Three ways in" /tmp/page.html      # expect 1
grep -c "Every journey has its own" /tmp/page.html  # expect 0
```

Deploy is Cloudflare Pages on push to `main`. Staging propagates in ~45–60 s.

---

## 9. Pitfalls (each one already cost time)

1. **Never `git add -A`.** The repo contains generated locale pages, `.DS_Store`, and a `middleware.json` with a key that `_middleware.ts` overwrites. It was already committed once by accident. Add files explicitly.
2. **Any new inline `<script>` breaks the page silently until you run `scripts/update_csp_hashes.py`.** CSP is hash-based with `unsafe-inline` removed. The script will print `verified: every inline script/handler is hashed` — if you do not see that line, stop.
3. **Full-page screenshots lie on long pages.** A 20,000 px capture duplicated the header and hero near the bottom (stitching artifact), which looks exactly like a real duplication bug. Verify with viewport screenshots at section offsets, plus `grep` counts of `<header`, `id="hero"`, `</html>`.
4. **Arbitrary Tailwind classes do nothing here.** There is no JIT build. `md:grid-cols-[1.05fr_0.95fr]` and `aspect-[16/10]` silently fail. Use a custom class in an inline `<style>` block. This exact mistake shipped once and left the closing section in one column.
5. **`.reveal` is forced visible** by the `v2au-failopen` stylesheet (`opacity:1!important`). Do not rely on reveal animations; they are a no-op by design so content survives JS failure.
6. **Image caching is keyed on filename.** Replacing bytes under an existing name does not update Cloudflare. Rename with a suffix (`-summer`) and update every reference, including `og:image`.
7. **`home-v2` has inherited quirks.** It once contained two `<main id="main">` elements and two identical numbers bands. The duplicate `<main>` still exists in `index.html` — fix it during cutover.
8. **OneDrive writes can fail with `Resource deadlock avoided`.** For Brandbook files, write to a temp file then `os.replace`; do not `cp` in place.

---

## 10. Open decisions for the client

1. **Top bar address.** The chrome shows only the registered North Sydney address, while the footer says the main office is Melbourne. Which one belongs in the utility bar? (Current: registered, labelled.)
2. **`foundingDate: 2024`** in JSON-LD against “20+ years” in the hero. Currently treated as two true claims (company age vs practitioner experience). Confirm.
3. **Partner visa figure `AUD 11,710`** is taken from `fees_data.py` (checked 2026-11-23). Confirm against current Schedule 1 before any production cutover.
4. **Image licensing.** All three heroes are AI concept stills with known defects (Opera House geometry, tram undercarriage, hands). Production needs licensed photography or commissioned shoots.

---

## 11. Definition of done

- [ ] No page contains `99.8` or a French service claim
- [ ] All 165 pages label registered vs main office
- [ ] Melbourne and Sydney city pages both have hero bands (B and A)
- [ ] Voice band rewritten, disclaimer intact
- [ ] `check_seo_invariants.py` OK; sitemap unchanged in count
- [ ] Probe `OVERFLOW=0px` at 390 and 1440 on every touched page
- [ ] Staging verified by `curl` + grep, not by local file
- [ ] Production still untouched until the client signs off