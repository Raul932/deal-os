# Live URL Analyzer: spot ads for any brand (issue #183) Design

## Context

The Live URL Analyzer (#40 backend, #43 drawer) takes one YouTube or TikTok link and streams its evidence. Today it finds a paid post only through the sponsor catalog:

- **Layer 1 (text):** `detect_post` reports a brand only when the title, description or tags name a catalog brand *and* there is a paid signal (the platform's paid flag, a strong term such as `#ad`, or a weak term on the brand's line).
- **Layer 2 (speech):** `audio_hits` sends a 30 s transcript piece to the model only when the dictionary finds a catalog brand in it. A spoken sponsor read for any other brand never reaches the model.
- **Layer 3 (frames, TikTok):** brands the vision call sees but the catalog lacks are left out of the ledger. The drawer still lists them as sightings (`visual_detections`), but nothing says whether they are an ad.
- No line in the result says "this post is an ad".

The catalog limit comes from ingestion: hundreds of videos on a 20-calls-a-day Gemini tier, and ledger rows that feed competitor conflicts, which need a brand with a category and competitors. Neither reason applies to *showing* what one pasted link advertises.

The catalog is meant to hold the roster's sponsors (#182), not every brand on the internet.

## Intent

When Emanuel or a rep pastes a link, the analyzer says whether the post is an ad and for which brand, with evidence a person can check (a quote and its second, a description line, the paid flag), whether or not the brand is in the catalog. A new brand in a roster creator's paid post can become a roster sponsor in one confirmed click.

## Goals

- Detect the advertised brand in any post, catalog or not, from the description, the speech and the frames together.
- Give a clear verdict: `ad`, `likely_ad` or `not_ad`, with a one-line reason.
- Show only evidence that is in the post, word for word.
- For a roster creator's post: offer "Add as roster sponsor" for a brand that is not in the catalog.

## Non-goals

- Changing ingestion, or the detection functions it shares with the analyzer (`detect_post`, `audio_hits`, `find_visual`).
- Reading on-screen paid labels ("Paid partnership", "Reclamă") in the frames. That needs a change to `contact_sheet_vision.md`. The prompt is shared with ingestion and is part of its cache key, so a change would call the vision model again for every cached post. TikTok's paid label already arrives as Apify's `isSponsored`. This is a follow-up.
- Instagram links.
- The catalog cleanup (#182).
- A history of past analyses.

## Anti-goals

- A brand or quote on screen that is not in the post. Every quote is checked word for word against its source.
- Ledger rows (`brand_exposures`) for a brand that is not in the catalog.
- A catalog write without a person's click.
- The model deciding the verdict. The model reports brands and evidence. The code applies the verdict rules.
- A YouTube run over 10 s (AC-12), or a run that ends without a final `done` or `error`.

## Approaches

1. **One "ad check" model call per link over everything (picked).** The call takes the title, description, tags, the paid flag, the whole transcript with seconds, and for TikTok the contact-sheet findings. It returns every advertised brand with its evidence. This finds ads with no disclosure words, such as a promo code pitch or "check out X". It costs one fast-tier call per uncached link.
2. **Spoken disclosure terms choose the pieces.** The dictionary looks for the `spoken` rows of `disclosure_terms.csv` (`în parteneriat cu`, `folosiți codul`) instead of brand names, and the model names the brand in those pieces only. This is cheaper, but it misses every ad without a disclosure phrase, and undisclosed ads are the ones worth spotting.
3. **Call the model only when some paid signal exists** (paid flag, any disclosure term, a link or a code in the description). This saves calls on plain videos, but it misses undisclosed ads too.

Emanuel handed over the how. Approach 1 is my call: one call per pasted link fits the budget, and it is the only approach that finds undisclosed ads.

## Design

### Graph

- **YouTube:** `{fetch_metadata ‖ fetch_transcript} → detect_text → {detect_audio_mentions ‖ detect_ad} → save_analysis`. `detect_ad` runs in parallel with Layer 2, so the extra call does not add to the 10 s. Because the two steps run at the same time, `detect_ad` does not see Layer 2's hits: the merge (below) removes the duplicates. *(Builder-check call: parallel, not after Layer 2, to keep AC-12.)*
- **Parallel state:** `detect_ad` writes its own keys (`ad`, `ad_note`) and never `notes`. `notes` has no reducer, and two parallel writes to it raise `InvalidUpdateError`.
- **TikTok:** `fetch_metadata → detect_text → build_contact_sheet → detect_visual_brands → detect_ad → save_analysis`. `detect_ad` reads the vision findings (catalog and `unknown` brands with their tile and description), so it runs after them.

### The ad check (`services/ad_detection.py`, prompt `prompts/detect_ad.md`)

The model's input:

```
PLATFORM: youtube | tiktok
PAID FLAG: yes | no            (YouTube paidProductPlacement, TikTok isSponsored)
TITLE: ...
DESCRIPTION:
...
TAGS: ...
TRANSCRIPT:                    (YouTube; every caption line, "[second] text")
[12] ...
SCREEN:                        (TikTok; one line per vision item, "tile 3, logo: Lidl bag")
...
```

Its answer (`AdFindings`, Pydantic, one retry on a validation failure, cached like every call):

- `brands`: a list of `{brand, kind, evidence}`.
  - `kind`: `disclosed` (the post says it is paid, sponsored, a partnership, or gives the brand's code), or `promotional` (it pushes the brand, with a link, a code or a call to buy, and gives no disclosure).
  - `evidence`: a list of `{source, quote, timestamp_sec}`. `source` is `description`, `title`, `speech` or `screen`. `quote` is copied verbatim, at most 20 words.
- A brand that is only mentioned, praised or criticised is not listed.

The prompt lists the Layer 1 brands as "already found in the text" so the model can add speech or screen evidence for them. Layer 2 runs at the same time, so the model may name its brands again; the merge handles that.

**Size and time limits** *(my call)*:
- The transcript is capped at 40,000 characters. A longer one is cut at a caption line, and the step detail says "transcript cut at m:ss".
- The YouTube ad call has its own 15 s limit (first set at 7 s; a real 40,000-character transcript took 8.7 s); the TikTok call has 30 s. A call that goes over is a failed ad check (`ad = None`, see Failure), so the run still ends with `save_analysis` done inside `YOUTUBE_RUN_TIMEOUT_S` (30 s). The 10 s target (AC-12) is measured on the logged duration.

**Checks in code, after the answer:**

- A `speech` quote must be found with `locate_quote` in a transcript chunk. Its second is the caption line's second, not the model's.
- A `description` or `title` quote must be in that text after `fold` (case and diacritics folded).
- A `screen` quote must match one vision item's brand or description.
- Evidence that fails is dropped. A brand with no evidence left is dropped. The step's detail reports the count dropped.
- The brand name is resolved against the catalog with `resolve_brand`, so a catalog brand is spelled as the catalog spells it, and `in_catalog` is set.

### The verdict (code)

- **`ad`**: the paid flag is on, or a Layer 1 or Layer 2 paid hit exists, or any kept brand is `disclosed`.
- **`likely_ad`**: there are kept brands, but none of the above is true.
- **`not_ad`**: no brand is kept.
- `reason` is built from the strongest signal, for example "Paid flag on; Glovo named in the description", or "Promo code for Brand X at 4:12, no disclosure".

### Contract (shared: tell Raul before the change)

```python
AdSource = Literal["paid_flag", "title", "description", "speech", "screen"]

class AdEvidence(BaseModel):
    source: AdSource
    quote: str
    timestamp_sec: int | None = None
    tile_index: int | None = None

class AdBrand(BaseModel):
    brand: str
    in_catalog: bool
    kind: Literal["disclosed", "promotional"]
    evidence: list[AdEvidence]

class AdVerdict(BaseModel):
    verdict: Literal["ad", "likely_ad", "not_ad"]
    reason: str
    brands: list[AdBrand]

UrlAnalysis.ad: AdVerdict | None = None   # None when the ad check failed
UrlAnalysis.on_roster: bool = False
```

- `brands` holds the model's brands *and* the Layer 1 and Layer 2 paid hits, one entry per brand, with the evidence of both. A Layer 1 hit is `disclosed` evidence from the `description`. A sponsored Layer 2 hit is `disclosed` evidence from `speech`.
- **Merge rules** *(my call)*: brands are matched by name after `resolve_brand` (catalog spelling) or `fold` (others). `disclosed` beats `promotional`. Evidence from both sides is kept, without exact duplicates (same source and quote). A Layer 2 mention with `is_sponsored = False` is not added; it stays in `audio_mentions` as today. If the model also lists that brand, it stays with the model's kind and evidence.
- `contracts/mocks/events_analyze_url.json` gets a `detect_ad` step and an `ad` example with a brand that is not in the catalog.
- `pnpm types` regenerates `contracts/openapi.json` and `frontend/lib/types.ts`.

### Storage

- `save_analysis` gets two new parameters, `ad` and `on_roster` (computed in `_save` today but never stored), and stores both in the `UrlAnalysis` JSON. It writes nothing new to `content_items`, `brand_exposures` or `sponsor_catalog`.
- For a roster creator's post, a catalog brand's ledger rows come from Layers 1–3, as today.

### Drawer (`UrlAnalysisResult.tsx`)

The Ads section goes first, above the existing lists:

```
Ads ─────────────────────────────────────────
● Ad · Paid flag on; Glovo named in the description
  Glovo            in catalog
    description  "cod GLOVO20 la prima comandă"
  Brand X          not in catalog      [Add as roster sponsor]
    speech 4:12  "folosiți codul X10 pe site"   ▶
```

- Verdict chip: `Ad`, `Likely ad` or `Not an ad`, with the reason.
- A `speech` row links to the video at that second, like the transcript rows do. A `screen` row names its tile and highlights it on the contact sheet.
- `ad = None`: one line, "Ad check failed: <why>". The rest of the drawer shows as today.

### Add as roster sponsor

- Shown only when `on_roster` is true and the brand is not in the catalog.
- **The form opens inside the drawer** *(my call: going to Setup would lose the drawer and its run)*. `AddSponsor` (`components/setup/AddSponsor.tsx`) today takes only `knownCategories`, calls `/api/sponsors/suggest` itself and is mounted only on Setup. It gets two optional props: `initialBrand` (fills the name and runs the suggest call at once, which fills the category and competitors) and `onSaved(sponsor)`. On Setup nothing changes.
- On save (`POST /api/sponsors`, which already reruns Layer 1), `onSaved` makes the drawer run the analyzer again on the same link. Cached calls make it quick, and Layers 1–3 now write the brand's ledger rows.
- A spoken-only ad still writes a ledger row only if the captions spell the brand as the catalog's name or a variant. This is a known limit.

### Failure

- A failed ad call (`LlmError`, `CacheMissError`, or over its time limit) is a note, the same as Layer 2's: `ad = None`, `ad_note` holds the reason, the run goes on, and `save_analysis` is still `done`.

### Model budget

- One fast-tier call per uncached link, plus the Layer 2 call (YouTube, only when a catalog brand is said) or the vision call (TikTok). An uncached link is at most two calls.

## Left to the builder

- The exact wording of the prompt and of the step details.
- Private helper names.
- How the drawer passes the prefilled values to the add form.
