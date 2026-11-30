# Photography standard — Visa2AU

One page. It governs every photograph and generated image on the site, and it is
deliberately **separate from the brandbook**: the brandbook controls type, colour
and layout; this controls what may appear in a frame. Applying brand colour to
photography is how a professional site starts to look like a template.

## The brief, in one line

**Australian life, seen quietly.** Real places and real people — a ferry queue, a
terrace street, a shared kitchen table — photographed or generated as atmosphere,
never as evidence.

## The rules

1. **No readable text inside the image.** It cannot be translated into the Russian
   and French twins, it is invisible to a screen reader, and generated text is
   garbled on close inspection. Documents, letters, screens and signs may appear as
   props, but they stay blank, folded, or out of focus. No legible form, no case
   number, no grant notice, no address.
2. **No logo, wordmark or crest of ours.** It becomes a watermark on an image we
   did not photograph, cannot be localised, and competes with the headline. Branding
   belongs on the OG card (`build_og_card.py`), not inside the picture. A foreign
   government's emblem or an airline's branding is still out — not a style choice,
   a factual error on an Australian migration page.
3. **People are welcome.** Faces, hands, families, commuters, students — allowed and
   encouraged. Three limits survive:
   - **Generated people are fictional.** Never present one beside a first-person
     client outcome ("our client was approved") as though it were that client.
   - **Stock photographs of identifiable individuals are for atmosphere only.** The
     Unsplash licence does not carry a model release, so such a photo must never sit
     in a context implying endorsement, testimonial or a specific case.
   - **No authority figures as props** — no police, border force, security or
     uniform presented as if in an official capacity.
4. **Documents are props, not records.** A folder, a blank form, a sealed envelope,
   an application on a desk: all fine. The line is legibility and specificity —
   nothing that could be read as proof of a visa outcome, a real application, or a
   client's matter. At thumbnail size it must read as "paperwork", nothing more.

Why rule 1 outranks taste: the mechanical gate (OCR, luminance, dHash, aspect)
**passed** a passport cover reading `PASSPORT` and a calendar header reading
`November`. The brief keeps text out; the gate is only a filter behind it.

## Palette: constrain the scene, not the pixels

The site's colour is amber `#f0a000`, cream `#fbf6ed`, navy `#1a2744`, near-black
`#0a0f1c`, terracotta `#c1622b`.

Do **not** tint photographs navy or gold. Constrain what is in the frame instead:

| share of frame | content |
| --- | --- |
| ~80% | neutral or natural surfaces — cream, pale oak, soft grey, sandstone, sky |
| ≤20% | one warm accent — brass, amber, a wooden edge, wattle |
| rarely | navy, and only as a dark object or shadow, never as a highlighted blue |

The reason is hierarchy: the amber call-to-action must be the most saturated thing
on the page. If the photograph also carries strong amber and navy, the button stops
pulling.

## Style lines: four looks, one per article, never a blend

The company is Australian, so the set should look Australian rather than generic
stock — but "slightly Australian" is a *finish*, not a prop list. An article picks
**one** line and stays in it. Mixing registers inside a single frame is how a set
starts looking like stock collage: a wattle sprig on the desk, a super-imposed
skyline and a wildlife cameo in the same picture read as a tourism brochure.

`scripts/fetch_blog_art.py` holds these lines in `STYLE_LINES` and picks the line
and one cue inside it deterministically from the slug, so a rebuild keeps the same
look. Choose by subject:

**1 · Quiet Documentary** — the default for anything about people and process.
Natural window light, low contrast, warm-neutral grade, muted saturation. People
candid, mid-task, faces not the subject. Cue lives in the background and is never
remarked on.

- eucalyptus canopy out of focus overhead
- a magpie on a paling fence, soft in the background
- a flyscreen door standing slightly open
- pale eucalyptus leaves in a plain glass jar
- a weathered timber paling with morning light across it
- a child's shoes by a front door, an adult's beside them

**2 · Warm Still Life** — for fees, documents, policy, money. No people. One object
does the work on a timber or laminate surface, sandstone-and-cream palette, one soft
light source from the side.

- a warm sandstone wall, ochre toned, softly lit
- sun-bleached linen on a timber table
- native wattle sprigs in a plain ceramic vase
- a eucalyptus branch shadow across a cream wall
- a kettle on a laminate bench with a 240 V socket in the background
- a pair of thongs by a back door

**3 · Coastal Light** — for visitor visas, holidays, arrival, family reunion.
High-key sun, bleached highlights, sand and salt, wide space. Slightly over-exposed
on purpose, never garish.

- a beach car park with surfboards on a roof rack
- a ferry crossing the harbour in flat morning light
- a river walk with mangroves at low tide
- coastal heath and bleached driftwood in the foreground
- a rotary clothesline with washing in the background
- an esky and a folded beach towel on a verandah

**4 · City Grain** — for employer sponsorship, skills, work. Cooler, flatter,
slightly overcast, brick and iron. Street-level and workmanlike.

- a sandstone terrace street with a tram line
- a red-brick terrace with an iron-lace balcony
- a laneway café table, cups and a folded paper
- a tram passing, motion-blurred, behind the subject
- a milk-bar awning on a quiet corner
- an unmarked high-vis vest on a hook

**Boundaries, common to all four lines:** no flags, no koalas, no "AUSTRALIA"
lettering, no souvenir clichés — identity comes from place, material and light.
**Real landmarks are stock-only**: a generated Opera House or Harbour Bridge comes
out wrong, so use real photography when the place must be true. Wildlife appears
only as a background detail, never as the subject, and never as a mascot.

**No generic Aboriginal-style overlay.** Dot-art, ochre hand-stencils and
"Indigenous-inspired" pattern layers are not a texture to apply: they are the
cultural property of particular peoples and artists, and a template motif on a
migration site is appropriation with a commercial edge. If an Aboriginal visual
element is wanted, the only honest route is a real artwork licensed from a named
artist with credit recorded in `CREDITS.md` — and the frame then belongs to that
artwork, not to a filter. Until that exists, carry Australian identity with the
cues above.

### Name the element, every time a picture is shown

An Australian cue that nobody can point at is decoration, not identity. Whenever
samples are presented — a pool, an A/B, a contact sheet, a single proposed hero —
**every image carries its cue in words beside it**, drawn from the list above:
*"ferry crossing the harbour, flat morning light"*, *"eucalyptus shadow across a
cream wall"*. Three reasons this is a rule rather than a nicety:

- **It is falsifiable.** `fetch_blog_art.py` already picks the cue deterministically
  from the slug, so the prompt claims one; stating it lets anyone check the frame
  actually contains it. A model asked for "coastal Australian light" will happily
  return a generic sunset.
- **It catches the silent failure.** A cue that is stated and then absent from the
  frame is a rejected candidate, not a judgement call. Say *"no cue visible —
  regenerate"* rather than shipping the frame and hoping.
- **It makes the set cohere.** At 200 px the approved cues read as one shoot; the
  naming is how a reviewer sees that without opening every file.

If a frame is generated without a cue from the list, it is a still-life or a
document prop, and it should say so explicitly — *"no Australian element: blank
envelope, desk prop"* — never be presented as though it carried one.

## Composition and grade

- **1536×864 at the end, from a 1536×1024 frame that is centre-cropped** — on
  MartLLM the crop is the cheap route (see model and cost); on Workers AI klein ask
  in multiples of 16 and resample once. Never upscale a smaller frame to reach the
  gate, and never crop from a square.
- The notable detail sits left of centre. Do not reserve a headline zone inside the
  image — the article template puts the headline **above** the image, so requested
  negative space only made frames emptier.
- One soft light source, no hard specular highlights (they band after AVIF).
- Warm-neutral grade, saturation −10 to −20%, blacks lifted slightly so dark mode
  does not read as a hole. Mean luminance between 60 and 200.
- **Consistency test:** at 200 px wide, the whole set should look like it came from
  one shoot. If one frame is a different light, distance or grade, it is wrong even
  if it is a good picture.

## Model and cost

**Model of record: `openai/gpt-image-2-6-flare`, bought through MartLLM**
(`https://api.martllm.com/v1/images/generations`, key `MCP_MARTLLM_API_KEY`). It is
the model the samples were chosen from, and it is the one to reach for first: the
cheapest route to a gate-passing hero measured so far, and the strongest
compositions in a six-topic A/B against `google/nano-banana-2-1`.

**Quote before every purchase.** `POST /v1/quote` prices one exact request without
charging; `GET /v1/models/<id>` gives the catalogue floor per resolution
(`pricing.resolutions[].usd`). `scripts/mart_quote.py` runs the whole matrix. Never
budget from the "best offer" badge on a model page — it is an advert, and two models
advertised at `$0.0086` and `$0.0113` billed `$0.0864` and `$0.0912`.

**The size you ask for is what you pay, and the enum is a trap.** The model offers
`1024x1024, 1024x768, 768x1024, 1536x1024, 1024x1536`. Ask for a size outside that
list — including the gate's own `1536x864` — and the request routes to a seller that
special-cases it at **ten times the price**:

| request | billed | returned |
| --- | --- | --- |
| `1536x1024` (offered) | **$0.0086** | 1536×1024 |
| `1536x864` (not offered) | $0.0864 | 1536×864 |

So the pipeline asks for **1536×1024 and centre-crops 80 px off each side to
1536×864** — a pure crop, no resample, no upscale, a tenth of the price. Do not
"fix" this by asking for 1536×864 directly.

`-edit` in the id (`…-flare-edit`) does **not** mean text-to-image is unavailable:
that model generates fine on `/v1/images/generations`, and only its `/v1/images/edits`
endpoint needs a source picture. Probe with a prompt-only call instead of inferring
the kind from the name. Its catalogue entry can read `available: false` while no
seller is serving it (`503 no_available_provider`) — transient, not a licence
problem.

**Fallback, quota-free: `@cf/black-forest-labs/flux-2-klein-4b`** on Workers AI
(~189 neurons a hero, ~52 heroes a day on the free allowance). Reach for it when the
MartLLM balance or a seller is down, not as a cost saving — `flux-2-dev` bills
~9,400–16,900 neurons, the whole 10,000/day allowance in one image, and
`klein-9b` buys marginally better faces for several times the cost.

Two behaviours of the model are not documented anywhere and cost a full day of quota to
discover, so they belong here:

- **It silently snaps each side to a multiple of 16.** Ask for `1440×810` and you get
  `1440×800`; no crop can invent the missing ten rows, so the gate rejects the frame as
  too small. Ask in multiples of 16 — `1440×816` or `1536×864` (96 and 54).
- **`1536×864` returns HTTP 500 on klein-4b**, while `1440×816` succeeds. The generator
  therefore asks for 1536×864, and on a 500 retries `1440×816` and resamples once to
  1536×864 with Lanczos. A 6.7% lift is invisible at the 768 px article column; a missing
  hero is not.

Multipart only: a JSON body is rejected with
`required properties at '/' are 'multipart'`. The output is JSON containing a
base64 JPEG, not an image body.

Quota exhaustion arrives as `code 429` with `daily free allocation` in the body, not as a
network error. It resets at **00:00 UTC (11:00 AEDT)** and the script prints that as a
sentence and exits `3`, so a cron run cannot mistake it for a rejected picture.
`flux-1-schnell` is kept only as the emergency path at ~173 neurons.

**Not available on this account:** Z-Image and Qwen-Image. `qwen` resolves to text models
only (`qwen3-embedding-0.6b`, `qwen2.5-coder-32b`, `qwen3.8-27b`). The whole text-to-image
roster is FLUX.2 ×3, FLUX.1 schnell, and Leonardo `phoenix-1.0` / `lucid-origin`. The two
klein models also accept an input image — they are tagged `edit`, so image-to-image works
even though the catalogue has no `image-to-image` task.

## Attribution

Never in the pixels. Record it where machines and editors can find it:

- `app/imgs/blog/CREDITS.md` — one line per image: model and prompt hash for
  generated art; photographer, Unsplash link and licence for stock.
- The page's `ImageObject` schema — `creditText` and `creator` for stock.
- No attribution is legally required by the Unsplash licence; we record it anyway,
  because provenance is the difference between a publication and a scraped page.
