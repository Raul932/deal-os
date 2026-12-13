# #182 Roster-only sponsor catalog Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The Setup sponsor list shows only roster sponsors (a roster `paid_ad` in the ledger, or added by hand), while Script-to-Sponsors, Market Radar, the brief form and the Vault keep every catalog brand.

**Architecture:** One stored column, `sponsor_catalog.added_by_user`. Roster status and the paid-post count are computed on every read from `brand_exposures` joined to roster creators. `GET /api/sponsors` filters to roster sponsors unless `include_market=true`; the service `list_sponsors` keeps returning every brand by default.

**Tech Stack:** Python 3.11, FastAPI, Pydantic v2, SQLite, pytest; Next.js 16, TypeScript, openapi-fetch, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-13-182-roster-sponsors-design.md`

## Global Constraints

- Scoped checks only. Never `pnpm check*`, a bare `uv run pytest`, a bare `pnpm --dir frontend test` or `next build`.
- Backend: from `backend/`, `uv run pytest tests/<file>.py -q`, plus `uv run ruff check`, `uv run ruff format --check`, `uv run pyright` on touched files.
- Frontend: `pnpm --dir frontend test <path>`, `pnpm --dir frontend exec eslint <files>`, `pnpm --dir frontend typecheck`.
- `schemas.py`, `contracts/` are shared: Emanuel tells Raul before the PR.
- `pnpm types` runs after the `Sponsor` model changes; its output is committed in the same PR.
- A roster sponsor: `added_by_user = 1`, or a `brand_exposures` row with `exposure_type = 'paid_ad'`, `brand = sponsor_catalog.brand`, by a creator with `org_id = <org>` and `is_roster = 1`.
- Query flag name: `include_market` (bool, default `false`).
- `add_sponsor` never clears `added_by_user` (`MAX(added_by_user, ?)`).
- Setup copy: `1 paid post`, `N paid posts`, `Added by hand` (at 0 posts).

## Review Focus

1. A watchlist creator (`is_roster = 0`) with a `paid_ad` for a market brand: the brand stays a market brand. Test in Task 2.
2. Re-running `scripts/seed_org.py` on an org whose user added a seed brand by hand: the mark stays. Test in Task 2.
3. A roster creator of **another org** with a `paid_ad` for the same brand string: no promotion. Test in Task 2.
4. The backfill runs only when the column is newly added: a second `create_tables` does not re-mark a brand the user later imported from the seed file. Test in Task 1.
5. A `safety_risk` or `organic_visual` exposure does not make a roster sponsor (only `paid_ad`). Test in Task 2.

---

### Task 1: `added_by_user` column and one-time backfill

Traces to: AC 1 (the 6 hand-added brands stay on the list), AC 6 (baseline).

**Files:**
- Modify: `backend/app/models/db.py`
- Test: `backend/tests/test_db.py`

**Interfaces:**
- Produces: column `sponsor_catalog.added_by_user INTEGER NOT NULL DEFAULT 0`.
- Produces: `_backfill_added_by_user(conn: sqlite3.Connection) -> None` in `db.py`, called by `create_tables` only when `_ensure_columns` added that column.

- [ ] **Step 1: Record the Deal Room baseline (AC 6), before any code change**

Run from `backend/`: `uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt > ../.superpowers/182-brief-before.txt`
Expected: the run finishes; the file lists the offer's excluded and blocked creators. (The script saves one offer in the real DB; that is how this repo checks a brief.)

- [ ] **Step 2: Write the failing tests**

```python
def test_new_db_has_added_by_user(conn) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(sponsor_catalog)")}
    assert "added_by_user" in cols

def test_backfill_marks_brands_outside_the_seed_file(tmp_path) -> None:
    # old DB: sponsor_catalog without added_by_user, rows "Pepsi" (in brands.csv) and "FOREO" (not)
    # create_tables(conn) -> Pepsi.added_by_user == 0, FOREO.added_by_user == 1

def test_backfill_runs_once(tmp_path) -> None:
    # after the first create_tables, set FOREO back to 0, call create_tables again -> still 0
```

Build the "old DB" by creating `sponsor_catalog` with the pre-#182 DDL (copy the current CREATE TABLE without the new column) plus `organizations`, then calling `create_tables`.

- [ ] **Step 3: Run them to see them fail**

Run: `uv run pytest tests/test_db.py -q -k "added_by_user or backfill"`
Expected: FAIL (no column).

- [ ] **Step 4: Implement**

Add the column to the `sponsor_catalog` DDL and to `ADDED_COLUMNS`. Make `_ensure_columns` return the set of `(table, column)` pairs it added; `create_tables` calls `_backfill_added_by_user` when `("sponsor_catalog", "added_by_user")` is in it. The backfill reads brand names from `SEED_DIR / "brands.csv"` (`app.config.SEED_DIR`, column `brand`, stripped) and runs `UPDATE sponsor_catalog SET added_by_user = 1 WHERE brand NOT IN (...)`. A missing file marks nothing.

- [ ] **Step 5: Run the tests**

Run: `uv run pytest tests/test_db.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

`git commit -m "#182: sponsor_catalog.added_by_user with a one-time backfill" -- backend/app/models/db.py backend/tests/test_db.py`

---

### Task 2: Service: roster status, paid-post count, `by_user` writes

Traces to: AC 2 and 3 (service side), AC 4 (Script-to-Sponsors), AC 5 (Market Radar), issue item 4 (promotion by a new paid exposure).

**Files:**
- Modify: `backend/app/models/schemas.py` (`Sponsor`)
- Modify: `backend/app/services/orgs.py`
- Modify: `backend/scripts/seed_org.py`
- Test: `backend/tests/test_orgs_service.py`, `backend/tests/test_sponsor_match.py`, `backend/tests/test_radar.py`, `backend/tests/test_seed_org.py`

**Interfaces:**
- Consumes: column from Task 1.
- Produces: `Sponsor.is_roster_sponsor: bool = False`, `Sponsor.roster_paid_posts: int = 0`.
- Produces: `add_sponsor(conn, org_id, data: SponsorCreate, *, by_user: bool = False) -> tuple[Sponsor, bool]`.
- Produces: `import_sponsors_csv(conn, org_id, text: str, *, by_user: bool = False) -> ImportCounts`.
- Produces: `list_sponsors(conn, org_id, *, roster_only: bool = False) -> list[Sponsor]`.
- Unchanged: `find_sponsor`, `catalog_by_id`, `match_sponsor` (they keep reading every row).

- [ ] **Step 1: Write the failing tests** in `test_orgs_service.py`. Helper: `paid(conn, creator_id, brand, kind="paid_ad")` inserts a `brand_exposures` row directly (`category`, `posted_at="2026-12-01"`).

```python
def test_market_brand_is_not_listed_until_a_roster_paid_post(conn, org):
    add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    assert [s.brand for s in list_sponsors(conn, org.id, roster_only=True)] == []
    roster = add_creator(conn, org.id, CreatorCreate(name="Selly"))[0]
    paid(conn, roster.id, "Pepsi")
    [s] = list_sponsors(conn, org.id, roster_only=True)
    assert (s.brand, s.is_roster_sponsor, s.roster_paid_posts) == ("Pepsi", True, 1)

def test_hand_added_sponsor_is_listed_with_no_exposure(conn, org):
    add_sponsor(conn, org.id, SponsorCreate(brand="FOREO", category="beauty"), by_user=True)
    [s] = list_sponsors(conn, org.id, roster_only=True)
    assert (s.is_roster_sponsor, s.roster_paid_posts) == (True, 0)

def test_watchlist_paid_post_does_not_promote(conn, org): ...        # Review Focus 1
def test_other_org_roster_post_does_not_promote(conn, org): ...      # Review Focus 3
def test_only_paid_ad_counts(conn, org): ...                          # Review Focus 5: safety_risk, organic_visual
def test_seed_rerun_keeps_the_hand_mark(conn, org):                   # Review Focus 2
    # add_sponsor(..., by_user=True) then add_sponsor(same brand, by_user=False) -> still roster
def test_list_sponsors_default_returns_every_brand(conn, org):
    # one market brand + one hand-added -> both returned, market one has is_roster_sponsor False
def test_setup_status_counts_roster_sponsors(conn, org):
    # one market brand + one hand-added -> setup_status(conn, org.id).sponsors_count == 1
```

In `test_sponsor_match.py` (AC 4):

```python
def test_slot_suggestions_include_a_market_brand(conn, org):
    add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    sponsors = list_sponsors(conn, org.id)
    assert not sponsors[0].is_roster_sponsor
    assert [b.brand for b in sponsor_match("soft_drinks", sponsors, CastConflicts())] == ["Pepsi"]
```

In `test_radar.py` (AC 5):

```python
def test_competitors_that_are_market_brands_still_expand(conn, org):
    wolt_catalog(conn, org)  # added with the default by_user=False: all market brands
    assert not any(s.is_roster_sponsor for s in list_sponsors(conn, org.id))
    opps = rivals(score_opportunities(conn, org.id, [draft()], [], TODAY, CFG))
    assert sorted(o.brand for o in opps) == ["Bolt Food", "Glovo", "Uber Eats"]
```

In `test_seed_org.py`: after `seed_org`, no catalog row has `added_by_user = 1`.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_orgs_service.py tests/test_sponsor_match.py tests/test_radar.py tests/test_seed_org.py -q`
Expected: the new tests FAIL (`roster_only` / `by_user` / fields unknown).

- [ ] **Step 3: Implement**

- `Sponsor` gets the two fields with defaults (hand-built `Sponsor` objects in tests keep working; FastAPI's output schema still marks them required).
- One SQL helper in `orgs.py`, `_SPONSOR_SELECT`, used by `list_sponsors`, `add_sponsor`'s read-back and `_get_sponsor`:

```sql
SELECT s.*,
  (SELECT COUNT(*) FROM brand_exposures b JOIN creators c ON c.id = b.creator_id
    WHERE c.org_id = s.org_id AND c.is_roster = 1
      AND b.exposure_type = 'paid_ad' AND b.brand = s.brand) AS roster_paid_posts
FROM sponsor_catalog s
```

  `_sponsor(row)` sets `roster_paid_posts` from the row when the key exists (else 0) and `is_roster_sponsor = bool(row["added_by_user"]) or roster_paid_posts > 0`.
- `list_sponsors(roster_only=True)` wraps it: `WHERE s.org_id = ? AND (s.added_by_user = 1 OR roster_paid_posts > 0)`, same `ORDER BY brand COLLATE NOCASE, id`.
- `add_sponsor`: the INSERT writes `added_by_user = int(by_user)`; the UPDATE sets `added_by_user = MAX(added_by_user, ?)`.
- `import_sponsors_csv` passes `by_user` to `add_sponsor`.
- `setup_status.sponsors_count` counts the same condition as `roster_only`.
- `scripts/seed_org.py` keeps calling `import_sponsors_csv` with the default (`by_user=False`); add no argument.

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_orgs_service.py tests/test_sponsor_match.py tests/test_radar.py tests/test_seed_org.py tests/test_production_graph.py tests/test_radar_counter.py -q`
Expected: PASS.

- [ ] **Step 5: Lint and types on touched files**

Run: `uv run ruff check app/services/orgs.py app/models/schemas.py tests/test_orgs_service.py tests/test_sponsor_match.py tests/test_radar.py tests/test_seed_org.py && uv run ruff format --check <same files> && uv run pyright <same files>`
Expected: no errors.

- [ ] **Step 6: Commit**

`git commit -m "#182: roster status and paid-post count on every sponsor read" -- <the files above>`

---

### Task 3: API: `include_market`, hand-added marks, contract

Traces to: AC 2, AC 3, issue items 2 and 6.

**Files:**
- Modify: `backend/app/api/sponsors.py`
- Modify: `contracts/mocks/sponsor.json`, `contracts/mocks/sponsors.json`
- Regenerate: `contracts/openapi.json`, `frontend/lib/types.ts`
- Test: `backend/tests/test_sponsors_api.py`

**Interfaces:**
- Consumes: Task 2's `list_sponsors(roster_only=...)`, `add_sponsor(by_user=...)`, `import_sponsors_csv(by_user=...)`.
- Produces: `GET /api/sponsors?include_market=<bool, default false>` returning `Sponsor[]` with `is_roster_sponsor` and `roster_paid_posts`.

- [ ] **Step 1: Write the failing tests** in `test_sponsors_api.py`

```python
def test_market_brand_hidden_until_a_roster_paid_post(client, conn, org_headers, org):  # AC 2
    add_sponsor(conn, org.id, SponsorCreate(brand="eMAG", category="ecommerce"))   # seeded market brand
    assert "eMAG" not in brands(client.get("/api/sponsors", headers=org_headers))
    assert "eMAG" in brands(client.get("/api/sponsors?include_market=true", headers=org_headers))
    creator_id = make_creator_with_posts(conn, org.id, [youtube_post()])  # "Vlog cu eMAG #ad"
    detect_creator(conn, creator_id, ...)                                    # writes the paid_ad row
    [row] = [s for s in client.get("/api/sponsors", headers=org_headers).json() if s["brand"] == "eMAG"]
    assert row["is_roster_sponsor"] and row["roster_paid_posts"] == 1

def test_posted_sponsor_is_listed_with_no_exposure(client, org_headers):           # AC 3
    r = client.post("/api/sponsors", headers=org_headers, json={"brand": "FOREO", "category": "beauty"})
    assert r.status_code == 201
    [row] = client.get("/api/sponsors", headers=org_headers).json()
    assert (row["brand"], row["roster_paid_posts"]) == ("FOREO", 0)

def test_csv_import_marks_rows_as_added_by_hand(client, org_headers): ...
```

Copy the `detect_creator` call from the existing test in this file that uses it. If `youtube_post()`'s default title does not produce a `paid_ad`, use the title that file already uses for a paid post.

- [ ] **Step 2: Run them to see them fail**

Run: `uv run pytest tests/test_sponsors_api.py -q`
Expected: new tests FAIL.

- [ ] **Step 3: Implement**

`list_sponsors` route gets `include_market: bool = False` and calls `orgs.list_sponsors(conn, org.id, roster_only=not include_market)`. `create_sponsor` and `import_sponsors` pass `by_user=True`. Add `"is_roster_sponsor"` and `"roster_paid_posts"` to every object in the two mock files (true / a count for the brands shown).

- [ ] **Step 4: Run the tests**

Run: `uv run pytest tests/test_sponsors_api.py tests/test_entities_api.py tests/test_mocks.py -q`
Expected: PASS (`test_entities_api` expects `sponsors_count == 2`; its sponsors come through `POST`, so they count).

- [ ] **Step 5: Regenerate types**

Run from the repo root: `pnpm types`
Expected: `contracts/openapi.json` and `frontend/lib/types.ts` change; `Sponsor` has `is_roster_sponsor: boolean` and `roster_paid_posts: number` (both required) and the route has `include_market?: boolean`.

- [ ] **Step 6: Lint, types, commit**

Run ruff and pyright on `app/api/sponsors.py tests/test_sponsors_api.py`.
`git commit -m "#182: GET /api/sponsors lists roster sponsors unless include_market" -- backend/app/api/sponsors.py backend/tests/test_sponsors_api.py contracts/ frontend/lib/types.ts`

---

### Task 4: Frontend: Setup row count, full catalog for the brief form and Vault

Traces to: AC 1 (Setup shows roster sponsors with their count), and keeps the brief form and Vault unchanged.

**Files:**
- Modify: `frontend/components/setup/SponsorList.tsx`
- Modify: `frontend/components/BriefIntake.tsx`, `frontend/components/BriefIntakeFromOffer.tsx`, `frontend/components/vault/VaultView.tsx`
- Test: `frontend/components/setup/SetupLists.test.tsx`, `frontend/components/BriefIntake.test.tsx`, `frontend/components/BriefIntakeFromOffer.test.tsx`, `frontend/components/vault/VaultView.test.tsx`

**Interfaces:**
- Consumes: Task 3's generated `Sponsor` type and `include_market` query.
- Produces: `paidPostsLine(sponsor: Sponsor): string` in `frontend/lib/setup.ts` → `"Added by hand"` at 0, `"1 paid post"`, `"N paid posts"`.

- [ ] **Step 1: Write the failing tests**

- `frontend/lib/setup.test.ts`: `paidPostsLine` gives the three strings above for 0, 1 and 4.
- `SetupLists.test.tsx`: the `sponsor()` helper gets `is_roster_sponsor: true, roster_paid_posts: 4`; a row shows `4 paid posts`; `get` is still called with `"/api/sponsors"` (no query).
- `BriefIntake.test.tsx`: `get` is called with `("/api/sponsors", { params: { query: { include_market: true } }, signal: expect.any(AbortSignal) })`.
- `BriefIntakeFromOffer.test.tsx`: `serverGet` is called with `("/api/sponsors", { params: { query: { include_market: true } } })`.
- `VaultView.test.tsx`: the mock matches on path as today; add an assertion that the sponsors call carries `include_market: true`.

- [ ] **Step 2: Run them to see them fail**

Run: `pnpm --dir frontend test frontend/lib/setup.test.ts frontend/components/setup/SetupLists.test.tsx frontend/components/BriefIntake.test.tsx frontend/components/BriefIntakeFromOffer.test.tsx frontend/components/vault/VaultView.test.tsx`
Expected: new assertions FAIL.

- [ ] **Step 3: Implement**

`SponsorList.tsx`: in the second line of each row, put `paidPostsLine(s)` first, then the competitors and the cooldown, joined by the existing ` · ` separator. Leave the `GET` call as it is. The three other components pass `{ params: { query: { include_market: true } } }` (plus `signal` where they pass it now).

- [ ] **Step 4: Run the tests, lint and typecheck**

Run the Step 2 command, then `pnpm --dir frontend exec eslint <touched files>` and `pnpm --dir frontend typecheck`.
Expected: PASS, no errors.

- [ ] **Step 5: UI rules**

Run `/impeccable audit` on the Setup sponsor list (memory rule: after every UI change). Fix what it finds in `SponsorList.tsx`.

- [ ] **Step 6: Commit**

`git commit -m "#182: Setup lists roster sponsors with their paid posts" -- <touched frontend files>`

---

### Task 5: Real-data check, issue and PR

Traces to: AC 1, AC 6, "Done when".

- [ ] **Step 1: Migrate and check the real DB (AC 1)**

Run from `backend/`: `uv run python -c "from app.models.db import connect, create_tables; c=connect(); create_tables(c)"`, then query Global Records Group: hand-added rows = the 6 brands (Aqua Carpatica, Borotalco, Cristim Lactate, FOREO, Huawei, Persil); `list_sponsors(roster_only=True)` count = 54 + any of the 6 without a paid post. Pick one seed brand with no roster `paid_ad` and confirm it is absent.

- [ ] **Step 2: Setup page on real data (AC 1)**

`pnpm dev`, open http://localhost:3000/setup: the list count matches Step 1, rows show paid-post counts, the chosen seed brand is absent.

- [ ] **Step 3: Deal Room after (AC 6)**

Run: `uv run python -m scripts.run_brief scripts/briefs/brief3_pepsi.txt > ../.superpowers/182-brief-after.txt`, then diff the excluded/blocked creator sections against Task 1 Step 1's file.
Expected: the same creators excluded and blocked, for the same reasons.

- [ ] **Step 4: Answer the open question on the issue**

`gh issue edit 182`: under "Open question", add the answer: automatic, because the analyzer writes the ledger only for roster creators and roster status is read from the ledger. Tick the acceptance criteria that passed. Link the spec and this plan.

- [ ] **Step 5: Open the PR**

Emanuel tells Raul about `schemas.py` and `contracts/` first. Then `git push -u origin fe/182-roster-sponsors` and `gh pr create` with "Closes #182", the acceptance criteria ticked, and the spec and plan in the PR. Report the link and stop.
