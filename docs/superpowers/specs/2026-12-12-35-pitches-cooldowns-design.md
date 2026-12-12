# Issue #35: pitch generator and cooldown expiry. Design

### Context
Issue #35 (Phase 4, H16–H17, backend lane). Both routes are stubs that return mock data (`backend/app/api/pitches.py`, `backend/app/api/radar.py:40`).
- Gate G4 / AC-10: every number in a generated pitch equals the source offer or campaign.
- The pitch modal is shared by the Deal Room, Radar and Production.
- Humans send every pitch. The backend only returns text.

### Decisions (Raul, 2026-12-12)
- **Strong model: Claude, added now.** An `anthropic` SDK client, model `claude-opus-5-5`, replaces the `client_for("strong")` that currently raises. #26 can reuse it. The key is `ANTHROPIC_API_KEY`, which is already in `.env.example`.
- **AC-10 uses placeholders.** The model never types a digit in the subject or body. It writes `{key}` for any fact, and the backend fills in formatted values.

### Approaches considered for AC-10
1. **Placeholders (chosen).** Correct by construction. A digit in the output fails schema validation, so `call_llm` retries automatically.
2. **Free text plus extracting numbers afterwards.** The prose is more natural, but number formats vary (`12.400`, `12,4k`), which causes false rejections and 502s.
3. **A fixed template where the model writes only reasons.** The safest option, but stiff, and it hardly uses the strong model.

### Behaviour
- **`POST /api/pitches`** takes `PitchRequest`: exactly one of `offer_id` or `campaign_id`.
  - Both, neither, or a `production_id` (that's Phase 5) → 422.
  - An unknown or other-org offer or campaign → 404.
  - Campaign target brand: `brand` from the request, or else the best-scoring opportunity for that campaign. Neither → 422 "brand is required".
- **Offer facts:** sender (org name), brand, category, included tier-1 creators (names), the tier-1 creators' combined median views, tier-1 and tier-2 totals in €, the tier-1 creator count, and the cooldown days.
- **Campaign facts:** sender, the competitor brand (`campaign.brand`), the target brand, category, total views, estimated spend in €, first and last seen dates, creator names, creator count, angle and key messages. When an opportunity matches, also its budget in €.
- **Evidence bullets** are built in code, not by the model:
  - **Campaign:** one line per evidence row: `"{creator_name} · {dd.mm.yyyy} · {evidence_url}"`. The link is copied byte for byte.
  - **Offer:** if it has a `source_campaign_id`, that campaign's evidence lines. Otherwise one line per included tier-1 creator: `"{name} · {median views} vizualizări mediane"`.
- **Language:** Romanian, at most 150 words, with a subject of at most 8 words (prep-pack prompt draft).
- **Number format:** integers like `400.000`, euros like `12.400 €`, dates like `01.12.2026`.
- **`GET /api/radar/cooldowns`:** roster creators (`is_roster = 1`) only. Each row is the latest `paid_ad` per creator and brand, plus that brand's catalog cooldown, or 60 days if the brand isn't in the catalog.
  - Listed when `0 <= days_left <= 30`, sorted by `ends_at`.
  - The cooldown is stored per brand in `sponsor_catalog`. The issue's "category cooldown" means that value.
- **Org scoping:** both routes are org-scoped through `CurrentOrg`.

### Non-goals
- Production + brand pitches (Phase 5).
- PDF output.
- Sending anything.
- Frontend changes.
- Changes to `schemas.py`, `.env.example` or other shared files. `PitchDraft` is internal to `services/pitches.py`.
