# Previews and internal slots (issue #27) — Design

Plan: `docs/superpowers/plans/2026-12-12-27-previews-internal-slots.md`


### Context: what #27 is and why

#27 is the last backend piece of Phase 3 and Gate G3 ("1 preview"). A producer sees a sponsor's product placed in their scene before pitching it. That picture goes into the sponsor pitch, so it must always say it is a concept (feature-structure: previews are never published). Internal slots show the group's own inventory in the same script, such as its festival or a catalog track, next to the sponsor slots.

### Decisions (Raul, 2026-12-12)

1. **Stacked on #25.** #27 needs saved slots and the analyze run, so it branches from #25's branch and wires into #25's graph and analysis directly.
2. **Packshots live in `data/packshots/<brand-slug>.png`** and are shared through `pnpm data:push`. A brand with no packshot gets a **422** with a readable message. The model always gets the reference.
3. **Internal assets are matched to scenes by one Gemini Flash call per script**, through `call_llm` (validated, cached, one retry). The call returns `{asset_id, scene_number, reason}`.

### My calls (correct me)

- **Brand slug:** `re.sub(r"[\W_]+", "-", fold(brand)).strip("-")` (`fold` from `services/orgs.py`). "Coca-Cola" → `coca-cola` and "Banca Transilvania" → `banca-transilvania`.
- **Image call:** Gemini `generateContent` over REST on `GEMINI_IMAGE_MODEL` (default `gemini-3.1-flash-image`). The body has the prompt text plus the packshot as an `inlineData` PNG part, and `generationConfig.responseModalities: ["IMAGE"]`. The image comes back as the first `inlineData` part. It reuses `GEMINI_API_KEY`. The new env var is read with a default, so `.env.example` does not need it; I'll mention it to Dev 2 rather than edit a shared file.
- **Two cache layers.** (a) `cached("images", {model, prompt, packshot_sha256}, …)` stores the raw base64 answer, as the repo rule requires for every external call. (b) The slot's own `preview_paths_json`: the same slot, brand (folded) and variant whose file still exists is returned with no work at all. That is the AC's "served from the cache".
- **Preview storage format** (#18's `vault._previews` left this to #27): `preview_paths_json` holds `[{"brand", "variant", "path"}]`, where `path` is relative to the app's base, like `media/previews/slot-7-pepsi-hero.png`. `slot_from_row` gets a `media_base` parameter and builds `SlotPreview.image_url = media_base + path`. The ledger's `evidence_frame_url` works the same way. A file is overwritten only by a regeneration for the same key.
- **Prompt:** `prompts/placement_preview.md` is the prep-pack draft. `{scene_description}` is the scene text cut to 800 characters at a word boundary. `{characters}` is the slot's character plus the cast characters named in the scene, or "two young adults" when there are none. Faces are never identifiable.
- **Watermark:** "Concept preview", white text on a 60%-black band along the bottom-right, about 4% of the image height. It is stamped after generation and before the file is written. The cached raw image is never stamped twice.
- **Who can get a preview:** any sponsor slot of the org in any status except `rejected`. An internal slot gets **409** (it has no sponsor). A slot with `safety_flag` gets **409** (it is never offered). Another org's slot gets 404. The brand need not be in the sponsor catalog: the packshot is the gate.
- **Errors:** a demo-mode cache miss or a missing key → 503. An image-model failure, or no image in the answer → 502. Both carry the same readable `detail` as `llm_http_errors`.
- **Timing (AC-07):** `generate_preview` logs `preview slot=<id> brand=<b> variant=<v> took <s>s cached=<bool>` through the `app` logger. `scripts/preview_slot.py` prints the same line for the issue comment.
- **Internal assets:** `internal_assets.yaml` (from #18) gains the org's `music_sync` tracks and `cameo` creators next to its owned events. Raul gives the real names before Task 4 (plan, prep list: "a few music-catalog tracks, owned events and cameo-ready creators"). The placement call sees only safe scenes. After the model answers, a placement is dropped if its asset is unknown, its scene is not a safe scene, or its asset was already placed. At most one internal slot per (scene, kind) is kept.
- **Internal slots are saved** in `placement_slots` with `is_internal=1`, `internal_kind` set to the kind, `category` set to the kind, `value_eur = internal_asset_price(base_price_eur)`, `fit_reason` set to the model's reason, `integration_level`, `character` and `fit_score` null, and `status='draft'`. They are the group's own promotion, not revenue. They never enter `slots`, the Budget Recovery Bar, publishing, `query_vault` or sponsor matching. Owned events still reach Tier 2 through #18's `owned_events`, as today.
- **No shared files change.** `Slot`, `SlotPreview`, `PreviewRequest`, `ProductionAnalysis.internal_slots` and the DB columns exist already. `pnpm types` is run once at the end and is expected to produce no diff.

### Non-goals

Location photos as base images, and DOCX (feature-structure "not in this build"). The Pillow composite fallback (packshot pasted on an empty scene) stays a demo-risk fallback, not built here. Per-brand pitches that attach previews (#41/#44). The preview panel UI (#31).

### Acceptance criteria → tasks

| AC (issue #27) | Task |
|---|---|
| `POST /api/slots/{id}/preview` (brand, subtle/hero) returns an image URL that loads; the file is under `data/media/previews/`; its path is stored on the slot | 3, 6 |
| Every preview carries a visible "Concept preview" watermark stamped by Pillow after generation; a test checks the stamping function | 1, 3 |
| AC-07: a watermarked preview for an approved slot in under 20 s; duration logged in the issue | 6 |
| The brand's packshot is passed to the image model as the reference image | 2 |
| The same slot, brand and variant asked a second time is served from the cache | 2, 3 |
| Script A analysis includes internal slots from the org's `internal_assets.yaml`: a catalog track for scene 6 and the owned festival for scene 3, each `is_internal` | 4, 5, 6 |
| `pnpm check:be` passes | every task |
