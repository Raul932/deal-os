# #164 Radar R7: story capture time (design)

Issue: #164. Plan source: `docs/plan/radar-improvements.md`, "Other improvements" item 2.
Branch `fe/164-story-capture-time`, based on `fe/158-radar-real-numbers` (PR #186).

## Problem

The Chrome export writes two times for each story in
`data/imports/chrome/stories/<platform>/<handle>.json`: `takenAt` (when the creator posted
it) and `capturedAt` (when the Chrome session saved the screenshot). `story_import._story`
reads only `takenAt` into `IngestedPost.posted_at`. `capturedAt` is lost.

The evidence viewer (`frontend/components/EvidenceViewer.tsx`) then says
"Story, captured <posted_at>; the original has expired." That label is wrong: it calls the
posting date the capture date. On real data the two differ by up to a day (andra: posted
12 Dec 09:08 UTC, saved 13 Dec 00:00 UTC; alinaceusan: posted 11 Dec, saved 12 Dec).

## Acceptance criteria (from the issue)

- AC 1: A real story's evidence shows both dates ("Story posted <date>, saved <date>").
- AC 2: `pytest` covers the import of `capturedAt`.

## Approach

Store the capture time on the post, and read it through the join that every exposure
already uses. No new column on `brand_exposures`.

1. **Data.** New nullable column `content_items.captured_at TEXT` (ISO 8601 string as the
   export gives it). Added in the `CREATE TABLE` and in `_ensure_columns` so existing DBs get
   it. Null for every non-story post and for stories imported before this change.
2. **Import.** `IngestedPost` gets `captured_at: str | None = None`. `story_import._story`
   sets it from `as_str(item.get("capturedAt"))`. `upsert_content_items` writes it, and the
   `ON CONFLICT` update overwrites it, as for the other fields.
3. **API.** `Exposure` (in `schemas.py`) gets `captured_at: datetime | None = None`, optional
   like `is_story`, so older fixtures and mocks need no value. `EXPOSURE_SELECT` in
   `services/creators.py` adds `ci.captured_at`; `exposure_from_row` maps it. Every exposure
   reader (profile, Radar campaigns, inbound, production, future stars, URL analysis) goes
   through these two, so all of them get the field with no other change.
4. **Contract.** `pnpm types` regenerates `contracts/openapi.json` and
   `frontend/lib/types.ts`. No mock has a story exposure, so no mock changes.
5. **UI.** In `EvidenceViewer`, the story line becomes:
   - with `captured_at`: "Story posted 12 Dec 2026, saved 13 Dec 2026; the original has
     expired."
   - without it (old rows): "Story posted 12 Dec 2026; the original has expired."
   Dates use the existing `formatPostedAt` (en-GB day, month, year). The "Posted" row in the
   details list stays. No new controls, so keyboard and target sizes do not change.

## Real data

Story rows in the shared DB now: adela_popescu (1 paid), bygabrielacristea (2 paid),
andra (1 paid, Kultho), plus suspected-only stories (alinaceusan, biancadragusanu18,
theorose.official, and the rest of bygabrielacristea and andra). Paid stories have a ledger
exposure and open in the evidence viewer. The existing rows have no `captured_at` until the
stories are imported again, so the real-data check re-runs ingestion for those creators on a
copy of the DB (`DATA_DIR` set to the scratchpad copy). Ingestion reads files and the disk
cache only; the cache copy keeps it offline.

## Rejected

- **A `captured_at` column on `brand_exposures`.** The capture time belongs to the post. A
  copy on each exposure would need every detector (text, visual) to write it and could drift.
  The join already gives `is_story` the same way.
- **Overwriting `posted_at` with `capturedAt`.** The posting date drives cooldowns and
  campaign windows; it must stay the creator's posting time.
- **A one-time backfill from the export files in `create_tables`.** It would read import
  files at DB start-up. Re-running ingestion does the same with code that already exists.
- **The saved date on unconfirmed leads (`LeadEvidence`, `LeadCard`).** The issue names the
  evidence viewer only, and `LeadCard` shows no per-item date today. It can follow later.
- **Showing the time of day.** The issue asks for dates; the viewer shows dates elsewhere.

## Assumptions

- "The exposure" in the issue means the `Exposure` API model, not a new DB column.
- "Saved" is the user-facing word for `capturedAt` (the issue's wording).
- `Exposure.captured_at` is a `datetime`, so a bad string in the DB would break the API.
  The importer keeps only values that `datetime.fromisoformat` accepts and stores null
  otherwise. The real files all use ISO 8601 (with `Z` or `+00:00`).

## Files

- `backend/app/models/db.py`, `backend/app/services/content.py`,
  `backend/app/services/story_import.py`, `backend/app/services/creators.py`,
  `backend/app/models/schemas.py`
- `backend/tests/test_story_import.py`, `backend/tests/test_ingest.py`,
  `backend/tests/test_creators_api.py`
- `contracts/openapi.json`, `frontend/lib/types.ts` (generated)
- `frontend/components/EvidenceViewer.tsx`, `frontend/components/EvidenceViewer.test.tsx`
