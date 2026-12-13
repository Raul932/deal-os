<!-- Issue #207. Spec: docs/superpowers/specs/2026-12-13-207-creator-pictures-design.md -->

# PR B · A picture for every creator: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each creator shows their own profile picture, served from disk.

**Architecture:** A new service finds the picture URL (YouTube channel, else TikTok profile), downloads it once to `data/media/avatars/<creator id>.jpg` and stores `/media/avatars/<id>.jpg` in `creators.avatar_url`. Indexing a creator calls it; a script backfills the existing rows. The existing `/media` route and `avatar_url` response fields carry it, so no response model changes.

**Tech Stack:** Python 3.11, FastAPI, SQLite, httpx2, pytest; React for the avatar.

**Spec:** `docs/superpowers/specs/2026-12-13-207-creator-pictures-design.md`.

## Global Constraints

- No change to `backend/app/models/schemas.py`, `contracts/` or `frontend/lib/types.ts`.
- Under `DEMO_MODE` no network call is made: a cache miss means "no picture", not an error.
- A picture failure never fails or flags a creator's index run.
- Tests never touch the network: inject `httpx2.Client` and the YouTube client.
- Real-data runs use a copy of the DB with `DATA_DIR`; the shared `data/deal_os.db` only on Raul's word.
- Tests are written and committed, not run. `ruff check`, `ruff format --check` and `pyright` on touched files; `typecheck` and eslint on the frontend file.

## Review Focus

- A creator with neither a YouTube channel nor a TikTok handle: returns `None`, row untouched.
- The picture URL answers 404 or a non-image body: no file written, `avatar_url` unchanged.
- A second run: no download when the file exists, unless `--refresh`.
- A stored `/media/avatars/…` path and a remote `https://…` URL both render in the avatar.
- The image fails to load in the browser: the initials tile shows, not a broken image.

### Task 1: The avatar service

**Files:** Create `backend/app/services/avatars.py`, `backend/tests/test_avatars.py`. Modify `backend/app/services/tiktok_apify.py`.

**Interfaces (produces):**
- `tiktok_apify.profile_avatar(handle: str, token: str | None, http: httpx2.Client | None = None) -> str | None`: the first `_author(item).avatar_url` among `fetch_profile(...)` items (the request ingest already cached).
- `avatars.larger(url: str, size: int = 240) -> str`: replaces YouTube's `=s<digits>` with `=s240`; other URLs unchanged.
- `avatars.find_picture_url(creator: sqlite3.Row, youtube: YouTubeClient | None, tiktok_token: str | None, http: httpx2.Client | None = None) -> str | None`: YouTube `channel_stats([channel_id], date.today())` first, then TikTok; `CacheMissError` and client errors count as "none".
- `avatars.avatar_rel_path(creator_id: int) -> str` = `f"media/avatars/{creator_id}.jpg"`.
- `avatars.save_picture(conn, creator_id: int, source: str | Path, http: httpx2.Client | None = None) -> str | None`: writes the bytes (download with `media.USER_AGENT` and `media.COVER_TIMEOUT_S`, or copy a local file), refuses a response whose content type is not `image/*`, sets `creators.avatar_url = "/" + avatar_rel_path(id)`, returns it.
- `avatars.ensure_picture(conn, creator, youtube, tiktok_token, http=None, *, refresh=False) -> str | None`: returns the stored path when the file exists and `refresh` is false; else find, save, return.

- [ ] **Step 1:** Tests in `test_avatars.py` (tmp `DATA_DIR`, fake YouTube client, `httpx2.MockTransport`): `larger("https://yt3.ggpht.com/abc=s88-c-k-c0x00ffffff-no-rj") == "https://yt3.ggpht.com/abc=s240-c-k-c0x00ffffff-no-rj"`; YouTube creator gets `/media/avatars/<id>.jpg`, the file holds the served bytes, the row is updated; a TikTok-only creator uses `authorMeta.avatar`; no handle → `None` and `avatar_url IS NULL`; a 404 → `None`, no file; a `text/html` body → `None`, no file; second call makes zero requests; `refresh=True` downloads again; `CacheMissError` from the YouTube client → `None`.
- [ ] **Step 2:** Implement `profile_avatar` and `avatars.py` to those signatures.
- [ ] **Step 3:** `uv run ruff check`, `ruff format --check`, `pyright` on the three files. Commit: `Creator pictures: find, download and store`.

### Task 2: Indexing and the backfill script

**Files:** Modify `backend/app/services/ingest.py`, `backend/tests/test_ingest.py` (the file that covers `ingest_creator`). Create `backend/scripts/avatars.py`, `backend/tests/test_avatars_cli.py`.

- [ ] **Step 1:** Test: `ingest_creator` on a creator with a channel leaves `avatar_url` set; when the picture step raises, the report has a warning starting `"picture:"`, `error` is `None` and the status is not `failed`.
- [ ] **Step 2:** In `ingest_creator`, after the YouTube step, call `ensure_picture(...)` inside its own `try`; on any exception append `f"picture: {error}"` to `report.warnings`.
- [ ] **Step 3:** Test the CLI with a fake YouTube client: `main(["--org", slug])` prints one line per creator (`<name>: picture saved` or `<name>: no picture found`) and a last line `N of M creators have a picture`; `main(["--creator", "7", "--file", path])` stores that file for creator 7; exit code 0 in both.
- [ ] **Step 4:** `scripts/avatars.py`, modelled on `scripts/ingest.py`: flags `--org SLUG` (default the demo org), `--creator ID`, `--file PATH` (needs `--creator`), `--refresh`. Run from `backend/`: `uv run python -m scripts.avatars`.
- [ ] **Step 5:** Lint and type-check the touched files. Commit: `Creator pictures: fetched at indexing, backfill script`.

### Task 3: The avatar on screen

**Files:** Modify `frontend/components/CreatorAvatar.tsx`. Create `frontend/components/CreatorAvatar.test.tsx`.

**Interfaces:** `CreatorAvatar({ name, src, size, className? })`: existing props plus `className`. Consumes `mediaUrl` from `frontend/lib/prospects.ts`.

- [ ] **Step 1:** Tests: `src="/media/avatars/3.jpg"` renders an `img` whose `src` is `${API_BASE_URL}/media/avatars/3.jpg`; an `https://` URL is used as given; `src={null}` renders the initials and no `img`; firing `error` on the image swaps it for the initials.
- [ ] **Step 2:** Pass `src` through `mediaUrl`; add `ring-1 ring-border` to the box (v0 `components/deal/avatar.tsx`); the initials tile uses `bg-surface-2`; merge `className` last so a caller can ask for `rounded-xl`.
- [ ] **Step 3:** `pnpm --dir frontend typecheck`, eslint on the two files. Commit: `Creator pictures: avatar loads stored pictures`. Open the PR.

**Acceptance criteria (issue B)**
- [ ] On a copy of the real DB, `uv run python -m scripts.avatars` stores a picture for every creator with a YouTube channel or a TikTok handle and names the ones left without.
- [ ] The pictures are files under `data/media/avatars/` and load with the network off.
- [ ] Indexing a creator fetches the picture; a picture failure does not fail the index (`test_ingest.py`).
- [ ] Under `DEMO_MODE` no network call is made (`test_avatars.py`).
- [ ] Creators list, profile, offer card, bench and blocked rows, cast picker and campaign card show the picture; a creator without one shows initials, never a stand-in face (`CreatorAvatar.test.tsx`).
- [ ] The contract check stays green: no response model changed.

## Rulings made while building

- The picture step is in `ingest.ingest_creator` (the indexing CLI), as planned. The app's
  on-demand indexing (`indexing.index_creator`, behind "Add creator") has its own flow and does
  not call it, so a creator added in the app gets a picture from the next `scripts.avatars` run.
  Adding the step there would put a YouTube request and a download into many existing indexing
  tests that count requests or build real HTTP clients; it is left for a follow-up.
- `test_ingest.py` gets an autouse fixture that makes the picture step a no-op, so the existing
  tests keep their call counts and make no request for it. The two picture tests put it back.
- `ensure_picture` re-reads the creator row in `ingest_creator`: the YouTube step may have just
  saved the channel ID from a handle.
- `larger` only rewrites `=s<digits>` on YouTube's image hosts (`ggpht.com`,
  `googleusercontent.com`), so a TikTok URL is never touched.
- The initials tile uses `bg-surface-2`, a token PR A (#206) adds. Until #206 is on main the tile
  has no fill (the initials still show).
