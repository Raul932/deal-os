# #164 Radar R7: story capture time (plan)

Spec: `docs/superpowers/specs/2026-12-13-164-story-capture-time-design.md`.
Worktree: `C:\Users\Emanuel Marcu\Documents\Github\deal-os-164`, branch
`fe/164-story-capture-time` (based on PR #186). Tests first in every step.

Acceptance criteria:
- AC 1: A real story's evidence shows both dates ("Story posted <date>, saved <date>").
- AC 2: `pytest` covers the import of `capturedAt`.

Scratch folder for real data: `S = C:\Users\Emanuel Marcu\AppData\Local\Temp\claude\s\965565420243\scratchpad\164`.

## Step 1: import keeps `capturedAt` (AC 2)

- Test first, `backend/tests/test_story_import.py`: in
  `test_labelled_story_becomes_sponsored_item`, assert
  `post.captured_at == "2026-12-12T09:05:00+02:00"`. New test: a story without
  `capturedAt`, and one with `"capturedAt": "yesterday"`, give `captured_at is None`. One
  more with the real export's `Z` form (`"2026-12-13T00:00:08.307Z"`) is kept.
- Code: `IngestedPost.captured_at: str | None = None` (`services/content.py`).
  `story_import._story` sets it from `capturedAt`, only when `datetime.fromisoformat`
  accepts it.
- Check: `uv run pytest tests/test_story_import.py -q`

## Step 2: `content_items.captured_at` is stored (AC 2)

- Test first, `backend/tests/test_ingest.py`,
  `test_ingest_stores_instagram_stories_with_screenshots`: give the story a `capturedAt`,
  select `captured_at` too and assert it is stored. A second `ingest_creator` run with a new
  `capturedAt` overwrites it.
- Code: `backend/app/models/db.py`: `captured_at TEXT` in `CREATE TABLE content_items` and
  `("content_items", "captured_at", "TEXT")` in the added-columns list.
  `services/content.py`: `UPSERT_SQL` inserts `captured_at` and updates it on conflict;
  `upsert_content_items` passes `p.captured_at`.
- Check: `uv run pytest tests/test_ingest.py -q -k stories`

## Step 3: `Exposure.captured_at` in the API (AC 1)

- Test first, `backend/tests/test_creators_api.py`: next to
  `test_profile_returns_exposure_with_evidence`, a story post with
  `captured_at = "2026-12-13T00:00:08.307Z"` and one ledger row; the profile's exposure has
  `is_story: true` and `captured_at` equal to that instant. A non-story exposure has
  `captured_at: null`.
- Code: `schemas.py` `Exposure.captured_at: datetime | None = None` (comment: when the
  Chrome session saved the story, #164). `services/creators.py`: `EXPOSURE_SELECT` adds
  `ci.captured_at`; `exposure_from_row` maps it.
- Checks:
  - `uv run pytest tests/test_creators_api.py tests/test_story_import.py tests/test_ingest.py -q`
  - `uv run pytest tests/test_radar_api.py tests/test_future_stars.py -q` (other
    `exposure_from_row` readers; run only the ones that exist)
  - `uv run ruff check <touched files>`, `uv run ruff format --check <touched files>`,
    `uv run pyright <touched files>`

## Step 4: regenerate the contract (AC 1)

- From the worktree root: `pnpm types`. Commit `contracts/openapi.json` and
  `frontend/lib/types.ts`. No mock has a story exposure; `captured_at` is optional, so the
  mocks stay valid.
- Check: `git diff --stat contracts frontend/lib/types.ts` shows only `captured_at`.

## Step 5: evidence viewer shows both dates (AC 1)

- Test first, `frontend/components/EvidenceViewer.test.tsx`: replace the "Story, captured"
  case with:
  - story with `captured_at`: text
    `Story posted ${formatPostedAt(posted_at)}, saved ${formatPostedAt(captured_at)}; the original has expired.`
  - story with `captured_at: null` or missing: `Story posted <date>; the original has expired.`
  - non-story: no story line (existing test stays).
- Code: `frontend/components/EvidenceViewer.tsx`, the `is_story` paragraph only.
- Checks:
  - `pnpm --dir frontend test components/EvidenceViewer.test.tsx`
  - `pnpm --dir frontend exec eslint components/EvidenceViewer.tsx components/EvidenceViewer.test.tsx`
  - `pnpm --dir frontend typecheck`

## Step 6: real-data check (AC 1)

1. Copy to `S`: `data/deal_os.db`, `data/imports/`, `data/cache/` from the main checkout
   (never write the shared DB).
2. From `backend/`, with `DATA_DIR=S`: re-import the four story creators:
   `uv run python -m scripts.ingest "Andra" "Adela Popescu" "Gabriela Cristea" "Alina Ceusan"`
   (cached; no network call expected).
3. SQL on the copy: every `is_story = 1` row of these creators has `captured_at` equal to
   its file's `capturedAt` (e.g. andra's `story-4050410029826853956`:
   `2026-12-13T00:00:08.307Z`).
4. Backend on port 8164 with `DATA_DIR=S`; `GET` the exposures of Andra's profile (or the
   Radar campaign for `kultho_foreverdiamonds`): exposure 289 has `captured_at`. Same for
   Borotalco (adela_popescu, 282) and FOREO (bygabrielacristea, 286/287).
5. Frontend on port 3164 with `NEXT_PUBLIC_API_URL=http://localhost:8164`; open the Radar
   campaign card, open the story evidence: the dialog says
   "Story posted 12 Dec 2026, saved 13 Dec 2026; the original has expired." Screenshot for
   the PR. Stop only the two processes started here.

## Step 7: PR

- Tick the issue's checkbox and AC with `gh issue edit 164`.
- Push `fe/164-story-capture-time`, open the PR to `main` with "Closes #164", the evidence
  from step 6, the checks run, and a note that the branch is based on PR #186.
