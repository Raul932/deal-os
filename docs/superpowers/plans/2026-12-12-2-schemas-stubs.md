# API contract (issue #2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every endpoint of the API contract answers with a typed fixture, the 11-table
organization-scoped SQLite database exists with a seeded demo organization, and the
generated TypeScript types are committed.

**Architecture:** Pydantic models in one shared file are the contract. One FastAPI router
per resource returns fixtures from `contracts/mocks/` through a single loader; two routes
(`GET`, `POST /api/orgs`) are real and backed by `services/orgs.py`, which the seed script
also uses. One `current_org` dependency guards every scoped router.

**Tech Stack:** Python 3.11, `uv`, FastAPI 0.168 (built-in `fastapi.sse`), Pydantic 2.14,
stdlib `sqlite3`, PyYAML, python-multipart, pytest, ruff, pyright strict;
`openapi-typescript` for the generated types.

**Spec:** `docs/superpowers/specs/2026-12-12-2-schemas-stubs-design.md` (Part 1 above). The
route table, model list and table list there are the exact names to implement.

## Global Constraints

- Run Python only as `uv run ...` from `backend/`. Add packages with `uv add`.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run pyright` (strict) and
  `uv run pytest -q` must pass at every commit. Line length 100.
- Lane: edit only `backend/`, `contracts/`, `docs/superpowers/` and the two generated files.
  Do not edit `frontend/` by hand, `.env.example`, root `package.json`, `CLAUDE.md`,
  `.claude/` or `.github/`.
- `contracts/openapi.json` and `frontend/lib/types.ts` are only ever written by `pnpm types`.
- Every file read or written passes `encoding="utf-8"` (Windows defaults to cp1252).
- No response body is written in Python under `backend/app/api/`; bodies come from
  `contracts/mocks/`.
- Never push to `main`, never force-push, never `--no-verify`.
- Commit messages end with `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`.

## Review Focus

Inputs the spec implies but its acceptance criteria do not test; each has a test in the task
named.

1. A CSV saved from Excel starts with a UTF-8 byte-order mark: the first header must still
   be read as `name` / `brand` (Task 4).
2. Names with apostrophes and non-ASCII letters (`Carla's Dreams`, `Ted's Coffee`,
   `Vlad Neamțu`) come back from the database byte-for-byte equal (Task 4).
3. `seed_org` run twice leaves the same row counts, not doubled ones (Task 5).
4. `X-Org-Id` that is not a number (`abc`) gets a 4xx, not a 500 (Task 7).
5. A fresh clone with no database file: the API starts and `GET /api/orgs` returns `[]`
   (Task 7).

## File Structure

```
backend/
  app/config.py                 paths, FRONTEND_URL, PricingConfig, load_pricing
  app/main.py                   (modify) lifespan, operation IDs, include api_router
  app/models/__init__.py
  app/models/schemas.py         every model in the spec
  app/models/db.py              SCHEMA, TABLES, connect, create_tables
  app/services/__init__.py
  app/services/orgs.py          the only code that writes organizations, entities,
                                sponsors and creators
  app/api/__init__.py           api_router: scoped and unscoped routers assembled
  app/api/deps.py               get_db, current_org, Db, CurrentOrg
  app/api/mocks.py              mock, mock_list, mock_events
  app/api/{orgs,entities,sponsors,creators,briefs,offers,productions,slots,vault,
           radar,pitches,connect,analyze_url,proof}.py
  config/pricing.yaml
  scripts/create_db.py, scripts/seed_org.py
  tests/conftest.py, test_config.py, test_db.py, test_schemas.py, test_orgs_service.py,
        test_seed_org.py, test_mocks.py, test_org_scope.py, test_contract.py, test_sse.py
  tests/registry.py             FIXTURES: fixture name → (model, is_list), shared by tests
contracts/mocks/*.json          28 fixtures (delete .gitkeep)
contracts/openapi.json, frontend/lib/types.ts   regenerated
README.md                       (modify) two seed commands under "Start"
docs/superpowers/specs/2026-12-12-2-schemas-stubs-design.md
docs/superpowers/plans/2026-12-12-2-schemas-stubs.md
```

## Before Task 1: bookkeeping

- [ ] Save Part 1 and Part 2 of this document to the two `docs/superpowers/` paths above and
  commit them (`docs: spec and plan for #2`).
- [ ] Edit issue #2 with a targeted replacement of one acceptance-criteria line (Decision 6):
  read the live body with `gh issue view 2 --json body`, replace only that line, write it
  back with `gh issue edit 2 --body-file`. Do not regenerate the body.
- [ ] Tell the coordinating session (SendMessage) that the criterion changed and why.

---

### Task 1: Paths and pricing config  (AC 10)

**Files:**
- Create: `backend/app/config.py`, `backend/config/pricing.yaml`
- Test: `backend/tests/test_config.py`
- Modify: `backend/pyproject.toml`, `backend/uv.lock` via `uv add pyyaml` and
  `uv add --dev types-pyyaml`

**Interfaces:**
- Produces: `REPO_ROOT`, `BACKEND_ROOT`, `MOCKS_DIR` (`REPO_ROOT/contracts/mocks`),
  `SEED_DIR` (`BACKEND_ROOT/seed`), `PRICING_PATH` (`BACKEND_ROOT/config/pricing.yaml`):
  `Path` constants. `FRONTEND_URL = "http://localhost:3000"`.
  `data_dir() -> Path` (env `DATA_DIR` read at call time, else `REPO_ROOT/"data"`; creates
  the directory). `db_path() -> Path` (`data_dir()/"deal_os.db"`).
  `PricingConfig` (Pydantic, `extra="forbid"`) with exactly: `creator_cpm_eur`
  (`default: float`, `by_tier: dict[str, float]`), `slot_base_eur: dict[str, float]`,
  `integration_multiplier: dict[str, float]`, `cast_reach_factor`
  (`per_million_median_views: float`, `max: float`), `tier2_budget_multiplier: float`,
  `campaign_gap_days: int`, `campaign_min_creators: int`.
  `load_pricing(path: Path | None = None) -> PricingConfig`.

- [ ] **Step 1: Write the failing tests**

```python
def test_pricing_yaml_has_the_seven_keys() -> None:
    raw = yaml.safe_load(PRICING_PATH.read_text(encoding="utf-8"))
    assert set(raw) == {
        "creator_cpm_eur", "slot_base_eur", "integration_multiplier", "cast_reach_factor",
        "tier2_budget_multiplier", "campaign_gap_days", "campaign_min_creators",
    }

def test_load_pricing_values() -> None:
    p = load_pricing()
    assert p.creator_cpm_eur.default == 10
    assert p.creator_cpm_eur.by_tier == {"micro": 8, "mid": 10, "top": 14}
    assert p.slot_base_eur == {"film": 6000, "youtube_show": 2500, "music_video": 3000}
    assert p.integration_multiplier == {"subtle": 1.0, "prop": 2.0, "hero": 4.0}
    assert (p.cast_reach_factor.per_million_median_views, p.cast_reach_factor.max) == (0.25, 2.0)
    assert (p.tier2_budget_multiplier, p.campaign_gap_days, p.campaign_min_creators) == (2.2, 21, 2)

def test_data_dir_follows_env(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "d"))
    assert data_dir() == tmp_path / "d" and data_dir().is_dir()
    assert db_path() == tmp_path / "d" / "deal_os.db"
```

- [ ] **Step 2:** Run `uv run pytest tests/test_config.py -q`. Expected: fails on import of `app.config`.
- [ ] **Step 3:** Add the dependencies, write `pricing.yaml` with the values asserted above
  under the first-line comment `# placeholder values: set before the event, tune in Phase 6`,
  and implement `app/config.py`.
- [ ] **Step 4:** Run the test file, then `uv run ruff check . && uv run ruff format --check . && uv run pyright`. Expected: all pass.
- [ ] **Step 5:** Commit: `Add paths and pricing config (#2)`.

### Task 2: Database schema and `create_db`  (AC 4)

**Files:**
- Create: `backend/app/models/__init__.py`, `backend/app/models/db.py`,
  `backend/scripts/create_db.py`, `backend/tests/conftest.py`
- Test: `backend/tests/test_db.py`

**Interfaces:**
- Consumes: `db_path()` from Task 1.
- Produces: `TABLES: tuple[str, ...]` (the 11 names, in the spec's order);
  `SCHEMA: str` (`CREATE TABLE IF NOT EXISTS` for each, columns and uniques exactly as the
  spec's Database table); `connect(path: Path | None = None) -> sqlite3.Connection` with
  `row_factory = sqlite3.Row`, `check_same_thread=False` (FastAPI may open and use a
  connection on different worker threads) and `PRAGMA foreign_keys = ON`;
  `create_tables(conn: sqlite3.Connection) -> None`.
  `scripts.create_db.main() -> None`: connects, creates tables, prints the file path and
  table names.
  `conftest.py` fixture `conn` (sets env `DATA_DIR` to `tmp_path`, yields a connection with
  tables created, closes it).

- [ ] **Step 1: Write the failing tests**

```python
def test_creates_the_eleven_tables(conn) -> None:
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert set(TABLES) <= names and len(TABLES) == 11
    assert TABLES == ("organizations", "entities", "creators", "platform_connections",
                      "content_items", "brand_exposures", "sponsor_catalog", "productions",
                      "placement_slots", "campaigns", "offers")

@pytest.mark.parametrize("table", ["creators", "sponsor_catalog", "productions", "campaigns", "offers"])
def test_org_scoped_tables_have_org_id(conn, table) -> None:
    assert "org_id" in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}

def test_creators_index_status_defaults_to_pending(conn) -> None: ...
    # insert an organization and a creator without index_status; read back "pending"

def test_create_tables_is_idempotent(conn) -> None:
    create_tables(conn); create_tables(conn)

def test_create_db_script_writes_the_file(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path)); create_db.main()
    assert (tmp_path / "deal_os.db").is_file()

def test_foreign_keys_are_enforced(conn) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO entities (org_id, name, kind) VALUES (999, 'x', 'label')")
```

- [ ] **Step 2:** Run `uv run pytest tests/test_db.py -q`. Expected: import error.
- [ ] **Step 3:** Implement `db.py`, `create_db.py` and the `conn` fixture.
- [ ] **Step 4:** Run tests, ruff, pyright. Then `uv run python -m scripts.create_db` and
  check that `data/deal_os.db` exists in the repo root (it is gitignored).
- [ ] **Step 5:** Commit: `Add the 11-table SQLite schema and create_db (#2)`.

### Task 3: Schemas  (AC 1, AC 11 groundwork)

**Files:**
- Create: `backend/app/models/schemas.py`
- Test: `backend/tests/test_schemas.py`

**Interfaces:**
- Produces: every type alias and model in the spec's Models section, with those exact names
  and field names. `fit_score` is constrained `ge=1, le=10`. `AnalyzeUrlEvent` subclasses
  `RunEvent`. `SponsorUpdate` fields all default to `None`.

- [ ] **Step 1: Write the failing tests**

```python
LLM_KEY_FIELDS = {   # the implementation plan's Schemas table, verbatim
    ParsedBrief: {"brand", "category", "budget_eur", "target_age_bands", "target_countries",
                  "objectives", "mandatory_messages", "exclusions", "timeline"},
    CompetitorExpansion: {"category", "competitors", "adjacent_categories", "cooldown_days",
                          "name_variants"},
    AudioMention: {"brand", "is_sponsored", "quote", "timestamp_sec", "confidence"},
    VisualDetection: {"brand", "tile_index", "kind", "description", "confidence"},
    AudienceEstimate: {"age_band_shares", "confidence", "country_shares", "language_mix",
                       "sentiment"},
    Scene: {"scene_number", "heading", "text"},
    SceneOpportunity: {"scene_number", "source_lines", "category", "integration_level",
                       "character", "fit_score", "fit_reason", "safety_flag", "safety_reason"},
    SceneRewrite: {"original_lines", "subtle_lines", "hero_lines"},
    InVoiceConcept: {"title", "hook", "format", "beats", "quoted_snippet_id"},
    CampaignSummary: {"angle", "key_messages"},
    PitchEmail: {"subject", "body", "evidence_bullets"},
}

@pytest.mark.parametrize("model,fields", LLM_KEY_FIELDS.items())
def test_llm_schema_fields_match_the_plan(model, fields) -> None:
    assert set(model.model_fields) == fields

def test_run_event_fields() -> None:
    assert set(RunEvent.model_fields) == {"step", "status", "detail", "result_id"}
    assert set(AnalyzeUrlEvent.model_fields) == {"step", "status", "detail", "result_id", "result"}

@pytest.mark.parametrize("score", [0, 11])
def test_fit_score_is_one_to_ten(score) -> None:
    with pytest.raises(ValidationError):
        SceneOpportunity(scene_number=1, source_lines=[], category="coffee",
                         integration_level="prop", character=None, fit_score=score,
                         fit_reason="", safety_flag=False, safety_reason=None)

def test_sponsor_update_can_be_empty() -> None:
    assert SponsorUpdate().model_dump(exclude_none=True) == {}

def test_sponsor_create_defaults() -> None:
    s = SponsorCreate(brand="X", category="coffee")
    assert (s.cooldown_days, s.budget_tier, s.is_ecosystem_partner, s.competitors) == (60, "mid", False, [])
```

- [ ] **Step 2:** Run `uv run pytest tests/test_schemas.py -q`. Expected: import error.
- [ ] **Step 3:** Write `schemas.py` from the spec's Models section, grouped under the same
  five headings.
- [ ] **Step 4:** Run tests, ruff, pyright.
- [ ] **Step 5:** Commit: `Add the API contract models (#2)`.

### Task 4: Organization services  (AC 7)

**Files:**
- Create: `backend/app/services/__init__.py`, `backend/app/services/orgs.py`
- Modify: `backend/tests/conftest.py` (add fixture `org`: `create_org(conn, "Test Org")`)
- Test: `backend/tests/test_orgs_service.py`

**Interfaces:**
- Consumes: `connect`/tables (Task 2); `Organization`, `Entity`, `EntityCreate`, `Sponsor`,
  `SponsorCreate`, `CreatorSummary`, `CreatorCreate`, `ImportCounts` (Task 3).
- Produces (each write function commits):
  - `class OrgExistsError(ValueError)`
  - `slugify(name: str) -> str`: lower case, accents stripped, runs of other characters → `-`
  - `create_org(conn, name: str) -> Organization`: raises `OrgExistsError` if the slug exists
  - `get_org(conn, org_id: int) -> Organization | None`
  - `get_org_by_slug(conn, slug: str) -> Organization | None`
  - `list_orgs(conn) -> list[Organization]`: ordered by `id`
  - `add_entity(conn, org_id: int, data: EntityCreate) -> tuple[Entity, bool]`
  - `add_sponsor(conn, org_id: int, data: SponsorCreate) -> tuple[Sponsor, bool]`
  - `add_creator(conn, org_id: int, data: CreatorCreate) -> tuple[CreatorSummary, bool]`
    The `bool` is `True` when a row was created. An existing `(org_id, name)` or
    `(org_id, brand)` is updated in place: same `id`, no duplicate. `add_entity` on an
    existing name returns the existing row unchanged. New creators get
    `index_status = "pending"`, counts `0`.
  - `import_creators_csv(conn, org_id: int, text: str, *, force_watchlist: bool = False) -> ImportCounts`:
    columns `name, agency, is_roster, youtube_channel_id, youtube_handle, tiktok_handle,
    instagram_handle, notes`. `agency` is matched to an entity by name and created with kind
    `agency` if absent; blank → no entity. `is_roster` is true for `true/yes/1`
    (case-insensitive); `force_watchlist` makes every row `is_roster = False`.
  - `import_sponsors_csv(conn, org_id: int, text: str) -> ImportCounts`: columns `brand,
    category, competitors, adjacent_categories, cooldown_days, budget_tier, age_restriction,
    is_ecosystem_partner, notes`; list columns split on `;`; `is_ecosystem_partner` true for
    `yes/true/1`; blank `cooldown_days` → 60.
  - Both imports: strip a leading BOM; skip blank lines; a row with an empty `name`/`brand`
    counts as `skipped` and adds `"row N: missing name"` (or `brand`) to `errors`; a missing
    required header raises `ValueError("missing column: <name>")`.

- [ ] **Step 1: Write the failing tests**

```python
def test_slugify() -> None:
    assert slugify("Global Records Group") == "global-records-group"
    assert slugify("  Țară & Co. ") == "tara-co"

def test_create_and_list_orgs(conn) -> None:
    a = create_org(conn, "First"); b = create_org(conn, "Second")
    assert [o.id for o in list_orgs(conn)] == [a.id, b.id] and a.slug == "first"
    assert get_org(conn, a.id) == a and get_org(conn, 999) is None

def test_duplicate_org_name_raises(conn) -> None:
    create_org(conn, "Same")
    with pytest.raises(OrgExistsError): create_org(conn, "same")

def test_second_org_is_isolated(conn, org) -> None:           # AC 7
    other = create_org(conn, "Other Org")
    add_entity(conn, other.id, EntityCreate(name="Label B", kind="label"))
    add_sponsor(conn, other.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    add_creator(conn, other.id, CreatorCreate(name="Solo"))
    for table in ("entities", "sponsor_catalog", "creators"):
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE org_id = ?", (org.id,)).fetchone()[0] == 0
        assert conn.execute(f"SELECT COUNT(*) FROM {table} WHERE org_id = ?", (other.id,)).fetchone()[0] == 1

def test_add_is_an_upsert(conn, org) -> None:
    first, created = add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    again, created_again = add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks", cooldown_days=90))
    assert (created, created_again) == (True, False) and again.id == first.id and again.cooldown_days == 90

def test_import_sponsors_parses_lists_and_flags(conn, org) -> None:
    text = ("brand,category,competitors,adjacent_categories,cooldown_days,budget_tier,age_restriction,is_ecosystem_partner,notes\n"
            "Wolt,food_delivery,Glovo;Bolt Food,grocery_retail,60,high,,yes,n\n")
    assert import_sponsors_csv(conn, org.id, text) == ImportCounts(created=1, updated=0, skipped=0, errors=[])
    row = conn.execute("SELECT * FROM sponsor_catalog").fetchone()
    assert json.loads(row["competitors_json"]) == ["Glovo", "Bolt Food"] and row["is_ecosystem_partner"] == 1

def test_import_creators_links_agency_and_roster_flag(conn, org) -> None:
    text = ("name,agency,is_roster,youtube_channel_id,youtube_handle,tiktok_handle,instagram_handle,notes\n"
            "A,Label X,true,,@a,,,\nB,,false,,,,,\n")
    assert import_creators_csv(conn, org.id, text).created == 2
    a, b = conn.execute("SELECT * FROM creators ORDER BY name").fetchall()
    assert a["is_roster"] == 1 and a["entity_id"] is not None and a["youtube_handle"] == "@a"
    assert b["is_roster"] == 0 and b["entity_id"] is None and b["index_status"] == "pending"

def test_force_watchlist(conn, org) -> None: ...   # is_roster true in the file, 0 in the table

# Review Focus 1
def test_import_reads_a_csv_with_a_bom(conn, org) -> None:
    text = "﻿name,agency,is_roster,youtube_channel_id,youtube_handle,tiktok_handle,instagram_handle,notes\nA,,true,,,,,\n"
    assert import_creators_csv(conn, org.id, text).created == 1

# Review Focus 2
@pytest.mark.parametrize("name", ["Carla's Dreams", "Vlad Neamțu", "Ted's Coffee"])
def test_names_round_trip(conn, org, name) -> None:
    creator, _ = add_creator(conn, org.id, CreatorCreate(name=name))
    assert creator.name == name
    assert conn.execute("SELECT name FROM creators WHERE id = ?", (creator.id,)).fetchone()[0] == name

def test_import_skips_rows_without_a_name_and_reports_them(conn, org) -> None: ...
    # one good row, one with empty name → created 1, skipped 1, errors == ["row 2: missing name"]

def test_import_missing_column_raises(conn, org) -> None:
    with pytest.raises(ValueError, match="missing column: brand"):
        import_sponsors_csv(conn, org.id, "category\nx\n")
```

- [ ] **Step 2:** Run `uv run pytest tests/test_orgs_service.py -q`. Expected: import error.
- [ ] **Step 3:** Implement `services/orgs.py`.
- [ ] **Step 4:** Run tests, ruff, pyright.
- [ ] **Step 5:** Commit: `Add organization services (#2)`.

### Task 5: `seed_org`  (AC 5, AC 6, AC 7)

**Files:**
- Create: `backend/scripts/seed_org.py`
- Test: `backend/tests/test_seed_org.py`

**Interfaces:**
- Consumes: Task 4 functions; `SEED_DIR`; `connect`, `create_tables`.
- Produces: `DEMO_ORG_NAME = "Global Records Group"`;
  `DEMO_ENTITIES = (("Global Records", "label"), ("Selly Media Network", "agency"), ("Vidra Productions", "production_company"))`;
  `seed_demo_org(conn, seed_dir: Path = SEED_DIR) -> dict[str, ImportCounts | None]` with
  keys `creators`, `watchlist`, `sponsors` (`watchlist` is `None` when the file is absent);
  it gets or creates the organization by slug, adds the entities, then imports
  `creators.csv`, `watchlist.csv` (if present, `force_watchlist=True`) and `brands.csv`.
  `main() -> None`: connects, creates tables, seeds, prints the counts, the line
  `watchlist.csv not found in backend/seed: skipped` when absent, and
  `Demo organization id: <id> (send it as X-Org-Id)`.
  The module contains no SQL: it calls only `services/orgs.py`.

- [ ] **Step 1: Write the failing tests**

```python
def csv_rows(name: str) -> int:
    with (SEED_DIR / name).open(encoding="utf-8", newline="") as f:
        return sum(1 for _ in csv.DictReader(f))

def count(conn, table, org_id) -> int: ...

def test_seed_counts_equal_the_csv_rows(conn) -> None:          # AC 5
    seed_demo_org(conn)
    org = get_org_by_slug(conn, "global-records-group"); assert org is not None
    assert count(conn, "creators", org.id) == csv_rows("creators.csv")
    assert count(conn, "sponsor_catalog", org.id) == csv_rows("brands.csv")
    names = {r["name"]: r["kind"] for r in conn.execute("SELECT name, kind FROM entities WHERE org_id = ?", (org.id,))}
    assert names == {"Global Records": "label", "Selly Media Network": "agency", "Vidra Productions": "production_company"}

def test_missing_watchlist_does_not_fail(conn, tmp_path) -> None:   # AC 6
    for f in ("creators.csv", "brands.csv"): shutil.copy(SEED_DIR / f, tmp_path / f)
    assert seed_demo_org(conn, tmp_path)["watchlist"] is None

def test_watchlist_rows_are_not_roster(conn, tmp_path) -> None:     # AC 6
    for f in ("creators.csv", "brands.csv"): shutil.copy(SEED_DIR / f, tmp_path / f)
    (tmp_path / "watchlist.csv").write_text(
        "name,agency,is_roster,youtube_channel_id,youtube_handle,tiktok_handle,instagram_handle,notes\nOutside One,,true,,,,,\n",
        encoding="utf-8")
    assert seed_demo_org(conn, tmp_path)["watchlist"].created == 1
    assert conn.execute("SELECT is_roster FROM creators WHERE name = 'Outside One'").fetchone()[0] == 0

def test_seed_twice_keeps_the_counts(conn) -> None:                # Review Focus 3
    seed_demo_org(conn); seed_demo_org(conn)
    assert conn.execute("SELECT COUNT(*) FROM organizations").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM creators").fetchone()[0] == csv_rows("creators.csv")

def test_seed_script_contains_no_sql() -> None:                    # AC 7
    source = inspect.getsource(seed_org)
    assert "execute" not in source and "INSERT" not in source.upper()
```

- [ ] **Step 2:** Run `uv run pytest tests/test_seed_org.py -q`. Expected: import error.
- [ ] **Step 3:** Implement `scripts/seed_org.py`.
- [ ] **Step 4:** Run tests, ruff, pyright. Then `uv run python -m scripts.seed_org`.
  Expected output includes creators created 27, sponsors created 68, the watchlist line and
  the demo organization ID.
- [ ] **Step 5:** Commit: `Add seed_org for the demo organization (#2)`.

### Task 6: Fixtures and the mock loader  (AC 3)

**Files:**
- Create: `backend/app/api/__init__.py` (empty for now), `backend/app/api/mocks.py`, the 28
  JSON files in `contracts/mocks/` named in the spec's Routes table,
  `backend/tests/registry.py`
- Delete: `contracts/mocks/.gitkeep`
- Test: `backend/tests/test_mocks.py`

**Interfaces:**
- Consumes: `MOCKS_DIR`; all models.
- Produces: `STUB_EVENT_DELAY_S: float = 0.25`; with `M = TypeVar("M", bound=BaseModel)`
  (Python 3.11: no `def f[M]` syntax):
  `mock(name: str, model: type[M]) -> M`;
  `mock_list(name: str, model: type[M]) -> list[M]`;
  `mock_events(name: str, model: type[M]) -> AsyncIterator[M]` (yields each event of a list
  fixture, sleeping `STUB_EVENT_DELAY_S` between events, read at call time so a test can set
  it to 0). `name` is the file name without `.json`.
  `tests/registry.py`: `FIXTURES`, imported by the test files as
  `from tests.registry import FIXTURES`.

**Fixture content (values the tests pin; the rest is the builder's wording):**
- Creators (all names end in ` (mock)`): Anda Ionescu, Tudor Pavel, Mara Stan, Vlad Dobre,
  Ioana Radu (roster, `ready`), Radu Marin (watchlist). `creators.json` has all six, with at
  least one `indexing` and one `failed` with an `index_error`. `avatar_url` is `null`.
- `parsed_brief.json`: Pepsi, `soft_drinks`, `budget_eur` 40000, ages `16-24`, Romania.
- `offer.json`: `source` `brief`, `competitors` `["Coca-Cola"]`, `cooldown_days` 60.
  Tier 1 creators (median views, CPM, price): Tudor 820000 × 10 → 8200; Mara 450000 × 10 →
  4500; Vlad 1200000 × 14 → 16800; Ioana 300000 × 8 → 2400; `tier1.total_eur` 31900. One of
  them carries a `soft_warning` finding and one a `prior_partner` finding. `excluded` holds
  Anda with a `hard_block` finding whose exposure is a `paid_ad` for Coca-Cola posted
  2026-11-02. Tier 2 = the same four creators + the Script A beach-party slot
  (`soft_drinks`, `prop`, 15000) + one `owned_event` internal asset (20000);
  `tier2.total_eur` 66900.
- `production_analysis.json`: "Weekend la mare", `film`, Vidra Productions, budget 250000,
  cast Anda as `ANDA` and Tudor as `TUDOR`; 7 scenes, scene 5 `safety_flag` true and no slot
  on it; 8 sponsor slots following the prep pack's "What the pipeline should find" table
  (subtle 7500, prop 15000, hero 30000); the scene 6 `soft_drinks` slot has Pepsi in
  `blocked_brands` with Anda's Coca-Cola exposure and a `rewrite`; 2 `internal_slots`
  (`music_sync` scene 6, `owned_event` scene 3); exactly two slots `approved` (one prop, one
  hero) so `budget_recovery` is `covered_eur` 45000, `approved_slots` 2, `percent` 18.0.
- `campaigns.json`: Wolt (`food_delivery`, 4 watchlist creators, `total_views` 2100000) and
  Vodafone. `opportunities.json`: Glovo first (`is_active` false, highest score), then Bolt
  Food, Orange, Digi. `cooldowns.json`: Anda × Coca-Cola, `started_at` 2026-11-02,
  `ends_at` 2027-01-01.
- Event fixtures: one `running` and one `done` event per step, steps named after the graph
  nodes in the implementation plan's Graphs block; only the last event has `result_id` (1).
  `events_analyze_url.json`'s last event also has `result`.
- URLs: only `https://example.com/mock/...` and `https://placehold.co/...`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/registry.py
FIXTURES: dict[str, tuple[type[BaseModel], bool]] = {     # name → (model, is_list)
    "setup_status": (SetupStatus, False), "entities": (Entity, True), "entity": (Entity, False),
    "sponsors": (Sponsor, True), "sponsor": (Sponsor, False),
    "sponsor_suggestion": (CompetitorExpansion, False), "import_counts": (ImportCounts, False),
    "creators": (CreatorSummary, True), "creator": (CreatorSummary, False),
    "creator_profile": (CreatorProfile, False), "parsed_brief": (ParsedBrief, False),
    "events_brief_run": (RunEvent, True), "offer": (Offer, False),
    "production_created": (ProductionCreated, False),
    "events_production_analyze": (RunEvent, True),
    "production_analysis": (ProductionAnalysis, False), "publish_result": (PublishResult, False),
    "slot": (Slot, False), "slot_preview": (SlotPreview, False), "vault": (Slot, True),
    "scan_counts": (ScanCounts, False), "campaigns": (Campaign, True),
    "opportunities": (Opportunity, True), "events_radar_build": (RunEvent, True),
    "cooldowns": (Cooldown, True), "pitch_email": (PitchEmail, False),
    "events_analyze_url": (AnalyzeUrlEvent, True), "proof_report": (ProofReport, False),
}

# tests/test_mocks.py
def test_every_fixture_file_is_registered_and_none_is_missing() -> None:
    assert {p.stem for p in MOCKS_DIR.glob("*.json")} == set(FIXTURES) and len(FIXTURES) == 28

@pytest.mark.parametrize("name", FIXTURES)
def test_fixture_validates_against_its_model(name) -> None:
    model, is_list = FIXTURES[name]
    (mock_list if is_list else mock)(name, model)

def test_list_fixtures_are_not_empty() -> None: ...

def test_offer_prices_add_up_to_the_cent() -> None:
    offer = mock("offer", Offer)
    for tier in (offer.tier1, offer.tier2):
        for c in tier.creators:
            assert c.price_eur == round(c.median_views_10 / 1000 * c.cpm_eur, 2)
        assert tier.total_eur == round(sum(c.price_eur for c in tier.creators if c.included)
            + sum(s.value_eur for s in tier.slots) + sum(a.price_eur for a in tier.internal_assets), 2)
    assert (offer.tier1.total_eur, offer.tier2.total_eur) == (31900, 66900)
    assert offer.tier1.total_eur <= offer.parsed_brief.budget_eur
    assert [f.severity for c in offer.excluded for f in c.findings] == ["hard_block"]

def test_budget_recovery_matches_the_approved_slots() -> None:
    a = mock("production_analysis", ProductionAnalysis)
    approved = [s for s in a.slots if s.status == "approved"]
    assert a.budget_recovery.covered_eur == sum(s.value_eur for s in approved) == 45000
    assert a.budget_recovery.approved_slots == len(approved) == 2
    assert a.budget_recovery.percent == round(45000 / 250000 * 100, 1)
    unsafe = {s.scene_number for s in a.scenes if s.safety_flag}
    assert unsafe == {5} and not [s for s in a.slots if s.scene_number in unsafe]
    assert len(a.slots) >= 4 and len(a.scenes) == 7

@pytest.mark.parametrize("name", ["events_brief_run", "events_production_analyze", "events_radar_build", "events_analyze_url"])
def test_event_streams_end_with_the_result_id(name) -> None:
    events = mock_list(name, FIXTURES[name][0])
    assert events[-1].status == "done" and events[-1].result_id is not None
    assert all(e.result_id is None for e in events[:-1])

def test_analyze_url_last_event_carries_the_result() -> None: ...

def test_mock_urls_point_only_at_placeholder_hosts() -> None:        # Decision 7
    # walk every string in every fixture; each one starting with "http" must have host
    # example.com or placehold.co
def test_mock_creator_names_say_mock() -> None:                      # Decision 7
    # walk every object: value of "creator_name", and of "name" in an object that has
    # "creator_id" or "handles", must end with " (mock)"

def test_mock_events_yields_in_order(monkeypatch) -> None: ...        # delay patched to 0
def test_unknown_fixture_raises_file_not_found() -> None: ...
```

- [ ] **Step 2:** Run `uv run pytest tests/test_mocks.py -q`. Expected: import error.
- [ ] **Step 3:** Implement `mocks.py`; write the 28 fixtures (UTF-8, LF, 2-space indent).
- [ ] **Step 4:** Run tests, ruff, pyright.
- [ ] **Step 5:** Commit: `Add contract fixtures and the mock loader (#2)`.

### Task 7: App wiring, real organizations endpoints, org scope  (AC 8, AC 9)

**Files:**
- Create: `backend/app/api/deps.py`, `backend/app/api/orgs.py`
- Modify: `backend/app/api/__init__.py`, `backend/app/main.py`, `backend/tests/conftest.py`
- Test: `backend/tests/test_org_scope.py`

**Interfaces:**
- Consumes: `connect`, `create_tables`; `create_org`, `list_orgs`, `get_org`,
  `OrgExistsError`; `mock`.
- Produces:
  - `deps.get_db() -> Iterator[sqlite3.Connection]` (opens with `connect()`, closes after
    the request); `deps.current_org(x_org_id: Annotated[int | None, Header()] = None, conn = Depends(get_db)) -> Organization`
    raising `HTTPException(400, "X-Org-Id header is required")` when missing and
    `HTTPException(404, f"Unknown organization: {x_org_id}")` when not found;
    `deps.Db = Annotated[sqlite3.Connection, Depends(get_db)]`;
    `deps.CurrentOrg = Annotated[Organization, Depends(current_org)]`.
  - `app.api.api_router`: `APIRouter(prefix="/api")` that includes `orgs.router` and (Task 9)
    `connect.router` directly, and a child `scoped = APIRouter(dependencies=[Depends(current_org)])`
    into which Tasks 8 and 9 include every other resource router.
  - `orgs.router` with `list_organizations`, `create_organization` (201; `OrgExistsError` →
    409 `"An organization with this name already exists"`), `get_setup_status` (takes
    `CurrentOrg`, returns `mock("setup_status", SetupStatus)`).
  - `main.py`: `FastAPI(..., lifespan=..., generate_unique_id_function=lambda route: route.name)`;
    the lifespan opens a connection, runs `create_tables`, closes it; `app.include_router(api_router)`.
    `/health` and CORS stay as they are.
  - `conftest.py`: fixtures `client` (depends on `conn`; `with TestClient(app) as c: yield c`),
    `org_headers` (`{"X-Org-Id": str(org.id)}`), and an autouse fixture that sets
    `mocks.STUB_EVENT_DELAY_S` to `0`.

- [ ] **Step 1: Write the failing tests**

```python
def test_list_orgs_comes_from_the_database(client, conn) -> None:      # AC 8
    assert client.get("/api/orgs").json() == []
    seed_demo_org(conn)
    body = client.get("/api/orgs").json()
    assert [o["name"] for o in body] == ["Global Records Group"] and body[0]["slug"] == "global-records-group"

def test_create_org_then_use_its_id(client) -> None:
    created = client.post("/api/orgs", json={"name": "New Agency"})
    assert created.status_code == 201
    assert client.get(f"/api/orgs/{created.json()['id']}", headers={"X-Org-Id": str(created.json()["id"])}).status_code == 200

def test_duplicate_org_is_409(client) -> None: ...
def test_blank_org_name_is_422(client) -> None: ...

def test_setup_status_needs_the_header(client, org) -> None:           # AC 9
    assert client.get(f"/api/orgs/{org.id}").status_code == 400
    assert client.get(f"/api/orgs/{org.id}", headers={"X-Org-Id": "9999"}).status_code == 404
    assert client.get(f"/api/orgs/{org.id}", headers={"X-Org-Id": "abc"}).status_code == 422   # Review Focus 4

def test_fresh_clone_without_a_database(tmp_path, monkeypatch) -> None:  # Review Focus 5
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "new"))
    with TestClient(app) as c:
        assert c.get("/api/orgs").json() == []
    assert (tmp_path / "new" / "deal_os.db").is_file()

def test_health_still_answers(client) -> None: ...
```

- [ ] **Step 2:** Run `uv run pytest tests/test_org_scope.py -q`. Expected: 404s / import error.
- [ ] **Step 3:** Implement `deps.py`, `orgs.py`, `api/__init__.py`, the `main.py` changes
  and the conftest fixtures.
- [ ] **Step 4:** Run the whole suite, ruff, pyright.
- [ ] **Step 5:** Commit: `Wire the API router, real organizations endpoints and the org header (#2)`.

### Task 8: JSON stub routers  (AC 1, AC 3, AC 9)

**Files:**
- Create: `backend/app/api/{entities,sponsors,creators,briefs,offers,productions,slots,vault,radar,pitches,proof}.py`
- Modify: `backend/app/api/__init__.py` (include them in `scoped`), `backend/pyproject.toml`
  and `backend/uv.lock` via `uv add python-multipart`
- Test: `backend/tests/test_contract.py`

**Interfaces:**
- Consumes: `mock`, `mock_list`; `scoped` router; all models.
- Produces: one `router = APIRouter(tags=["<module>"])` per module with the functions,
  paths, status codes, request types and `response_model`s of the spec's Routes table,
  SSE rows excluded (Task 9). Path and body parameters are declared and typed even though
  the stub ignores them, so they appear in the OpenAPI document. `parse_brief` raises
  `HTTPException(400, "Send text or a file")` when both are absent. Within `creators`,
  declare `/creators/import` before `/creators/{creator_id}`.

- [ ] **Step 1: Write the failing test**

`test_contract.py` holds the single table that defines "every row of the contract". Each
case: `method`, `path` (concrete), `template` (as declared), `status`, `fixture` name or
`None`, and request `kwargs`.

```python
CSV = {"file": ("x.csv", b"name\nA\n", "text/csv")}
JSON_CASES: list[Case] = [
    Case("GET", "/api/orgs/1", "/api/orgs/{org_id}", 200, "setup_status"),
    Case("GET", "/api/entities", "/api/entities", 200, "entities"),
    Case("POST", "/api/entities", "/api/entities", 201, "entity", json={"name": "Vidra Productions", "kind": "production_company"}),
    Case("DELETE", "/api/entities/1", "/api/entities/{entity_id}", 204, None),
    Case("POST", "/api/sponsors/suggest", "/api/sponsors/suggest", 200, "sponsor_suggestion", json={"brand": "Pepsi"}),
    Case("GET", "/api/sponsors", "/api/sponsors", 200, "sponsors"),
    Case("POST", "/api/sponsors", "/api/sponsors", 201, "sponsor", json={"brand": "Pepsi", "category": "soft_drinks"}),
    Case("PATCH", "/api/sponsors/1", "/api/sponsors/{sponsor_id}", 200, "sponsor", json={"cooldown_days": 90}),
    Case("DELETE", "/api/sponsors/1", "/api/sponsors/{sponsor_id}", 204, None),
    Case("POST", "/api/sponsors/import", "/api/sponsors/import", 200, "import_counts", files=CSV),
    Case("GET", "/api/creators", "/api/creators", 200, "creators"),
    Case("POST", "/api/creators", "/api/creators", 201, "creator", json={"name": "New One"}),
    Case("POST", "/api/creators/import", "/api/creators/import", 200, "import_counts", files=CSV),
    Case("POST", "/api/creators/1/reindex", "/api/creators/{creator_id}/reindex", 200, "creator"),
    Case("GET", "/api/creators/1", "/api/creators/{creator_id}", 200, "creator_profile"),
    Case("POST", "/api/briefs/parse", "/api/briefs/parse", 200, "parsed_brief", data={"text": "Buget: 40.000 EUR"}),
    Case("GET", "/api/offers/1", "/api/offers/{offer_id}", 200, "offer"),
    Case("POST", "/api/productions", "/api/productions", 201, "production_created",
         data={"title": "Weekend la mare", "type": "film", "budget_eur": "250000", "cast": '[{"creator_id": 1, "character": "ANDA"}]'},
         files={"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}),
    Case("GET", "/api/productions/1", "/api/productions/{production_id}", 200, "production_analysis"),
    Case("POST", "/api/productions/1/publish", "/api/productions/{production_id}/publish", 200, "publish_result"),
    Case("PATCH", "/api/slots/1", "/api/slots/{slot_id}", 200, "slot", json={"status": "approved"}),
    Case("POST", "/api/slots/1/preview", "/api/slots/{slot_id}/preview", 200, "slot_preview", json={"brand": "Pepsi", "variant": "hero"}),
    Case("GET", "/api/vault", "/api/vault", 200, "vault", params={"category": "soft_drinks"}),
    Case("POST", "/api/radar/scan", "/api/radar/scan", 200, "scan_counts"),
    Case("GET", "/api/radar/campaigns", "/api/radar/campaigns", 200, "campaigns"),
    Case("GET", "/api/radar/opportunities", "/api/radar/opportunities", 200, "opportunities"),
    Case("GET", "/api/radar/cooldowns", "/api/radar/cooldowns", 200, "cooldowns"),
    Case("POST", "/api/pitches", "/api/pitches", 200, "pitch_email", json={"offer_id": 1}),
    Case("POST", "/api/proof", "/api/proof", 200, "proof_report", json={"offer_id": 1, "creator_id": 2, "url": "https://example.com/mock/post/9"}),
]

@pytest.mark.parametrize("case", JSON_CASES, ids=lambda c: f"{c.method} {c.template}")
def test_stub_answers_with_its_fixture(client, org_headers, case) -> None:      # AC 1, AC 3
    r = client.request(case.method, case.path, headers=org_headers, **case.kwargs)
    assert r.status_code == case.status
    if case.fixture is None:
        assert r.content == b""
    else:
        model, is_list = FIXTURES[case.fixture]           # from tests.registry
        expected = TypeAdapter(list[model] if is_list else model).validate_json(
            (MOCKS_DIR / f"{case.fixture}.json").read_bytes())
        assert r.json() == TypeAdapter(type(expected)).dump_python(expected, mode="json")

@pytest.mark.parametrize("case", JSON_CASES, ids=lambda c: f"{c.method} {c.template}")
def test_scoped_route_rejects_missing_and_unknown_org(client, org, case) -> None:  # AC 9
    assert client.request(case.method, case.path, **case.kwargs).status_code == 400
    assert client.request(case.method, case.path, headers={"X-Org-Id": "9999"}, **case.kwargs).status_code == 404

def test_parse_brief_needs_text_or_file(client, org_headers) -> None:
    assert client.post("/api/briefs/parse", headers=org_headers).status_code == 400
```

(Compare with the fixture using whichever of `model_dump(mode="json")` / `TypeAdapter`
keeps pyright strict happy; the assertion is "response JSON equals the fixture re-serialised
through its model".)

- [ ] **Step 2:** Run `uv run pytest tests/test_contract.py -q`. Expected: 404 on every case.
- [ ] **Step 3:** `uv add python-multipart`; implement the eleven routers and include them.
- [ ] **Step 4:** Run the whole suite, ruff, pyright.
- [ ] **Step 5:** Commit: `Stub the JSON endpoints of the contract (#2)`.

### Task 9: SSE stubs, OAuth redirects, completeness  (AC 1, AC 2, AC 9)

**Files:**
- Create: `backend/app/api/connect.py`, `backend/app/api/analyze_url.py`
- Modify: `backend/app/api/{briefs,productions,radar}.py`, `backend/app/api/__init__.py`,
  `backend/tests/test_contract.py`
- Test: `backend/tests/test_sse.py`

**Interfaces:**
- Consumes: `mock_events`; `FRONTEND_URL`; `scoped`, `api_router`.
- Produces: `run_brief`, `analyze_production`, `build_counter_campaign`, `analyze_url` as
  `async def` generators declared with `response_class=EventSourceResponse` and return type
  `AsyncIterator[RunEvent]` (`AsyncIterator[AnalyzeUrlEvent]` for `analyze_url`), each
  yielding from `mock_events(<fixture>, <model>)`. `start_youtube_connect(creator_id: int)`
  and `finish_youtube_connect(code: str, state: str)` return `RedirectResponse(..., status_code=307)`
  to the targets in the spec's Routes table; `connect.router` is included in `api_router`
  directly (unscoped).

- [ ] **Step 1: Write the failing tests**

```python
SSE_CASES = [
    ("/api/briefs/run", "/api/briefs/run", "events_brief_run", {"json": {"brief": <parsed_brief.json as dict>}}),
    ("/api/productions/1/analyze", "/api/productions/{production_id}/analyze", "events_production_analyze", {}),
    ("/api/radar/opportunities/1/build", "/api/radar/opportunities/{opportunity_id}/build", "events_radar_build", {}),
    ("/api/analyze-url", "/api/analyze-url", "events_analyze_url", {"json": {"url": "https://example.com/mock/video/1"}}),
]

def read_events(response) -> list[dict[str, Any]]:
    # split the body on blank lines; each block has exactly one "data: " line holding JSON

@pytest.mark.parametrize("path,template,fixture,kwargs", SSE_CASES)
def test_stream_has_step_status_detail_and_ends_with_the_id(client, org_headers, path, template, fixture, kwargs) -> None:   # AC 2
    with client.stream("POST", path, headers=org_headers, **kwargs) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = read_events(r)
    assert len(events) == len(json.loads((MOCKS_DIR / f"{fixture}.json").read_text(encoding="utf-8")))
    assert all({"step", "status", "detail"} <= set(e) for e in events)
    assert events[-1]["result_id"] == 1 and events[-1]["status"] == "done"

def test_analyze_url_stream_ends_with_the_analysis(client, org_headers) -> None:
    # last event's "result" validates as UrlAnalysis

@pytest.mark.parametrize("path,template,fixture,kwargs", SSE_CASES)
def test_stream_needs_the_org_header(client, org, path, template, fixture, kwargs) -> None:    # AC 9
    assert client.post(path, **kwargs).status_code == 400

def test_oauth_start_redirects_to_the_callback(client) -> None:
    r = client.get("/api/connect/youtube/start", params={"creator_id": 3}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/api/connect/youtube/callback?code=mock&state=3"

def test_oauth_callback_redirects_to_the_profile(client) -> None:
    r = client.get("/api/connect/youtube/callback", params={"code": "mock", "state": "3"}, follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "http://localhost:3000/creators/3?connected=youtube"
```

Add to `test_contract.py`:

```python
UNSCOPED = {("GET", "/api/orgs"), ("POST", "/api/orgs"),
            ("GET", "/api/connect/youtube/start"), ("GET", "/api/connect/youtube/callback")}

def declared_operations() -> set[tuple[str, str]]:
    return {(m, r.path) for r in app.routes if isinstance(r, APIRoute) and r.path.startswith("/api")
            for m in r.methods}

def test_the_contract_has_37_operations_and_each_one_has_a_test() -> None:      # AC 1
    covered = {(c.method, c.template) for c in JSON_CASES} | {("POST", t) for _, t, _, _ in SSE_CASES} | UNSCOPED
    assert declared_operations() == covered and len(covered) == 37

def test_operation_ids_are_unique_function_names() -> None:                     # Decision 9
    ids = [op["operationId"] for path in app.openapi()["paths"].values() for op in path.values()]
    assert len(ids) == len(set(ids)) and {"get_offer", "run_brief", "list_organizations"} <= set(ids)

def test_every_response_model_is_in_the_openapi_document() -> None:             # AC 11
    names = set(app.openapi()["components"]["schemas"])
    assert {model.__name__ for model, _ in FIXTURES.values()} <= names
```

- [ ] **Step 2:** Run `uv run pytest tests/test_sse.py tests/test_contract.py -q`. Expected: new tests fail.
- [ ] **Step 3:** Implement the four SSE handlers and `connect.py`; include the routers.
- [ ] **Step 4:** Run the whole suite, ruff, pyright.
- [ ] **Step 5:** Commit: `Add SSE stubs and the OAuth redirects (#2)`.

### Task 10: Generated types, README, full check, pull request  (AC 11, AC 12)

**Files:**
- Regenerate: `contracts/openapi.json`, `frontend/lib/types.ts` (`pnpm types`)
- Modify: `README.md` (under "Start", after `pnpm dev`):
  `cd backend; uv run python -m scripts.seed_org` — "creates `data/deal_os.db` and the demo
  organization; prints the ID to send as `X-Org-Id`".

- [ ] **Step 1:** From the repo root run `pnpm types`. Expected: both files change;
  `frontend/lib/types.ts` contains `Offer`, `RunEvent`, `ProductionAnalysis`, `Campaign` and
  `operations["get_offer"]`. If `openapi-typescript` rejects the SSE `itemSchema`, stop and
  report: do not hand-edit either file.
- [ ] **Step 2:** Run `pnpm check:be` and `pnpm check:fe`. Expected: both pass.
- [ ] **Step 3:** Commit: `Regenerate the contract and types (#2)`, then run `pnpm check`.
  Expected: all three parts pass (`check:types` diffs against the commit, so it only passes
  once the generated files are committed).
- [ ] **Step 4: Smoke test on the real app.** `pnpm dev`, then:
  - `curl -s localhost:8000/api/orgs` → the demo organization (after Task 5's seed).
  - `curl -s -H "X-Org-Id: <id>" localhost:8000/api/offers/1` → the mock offer.
  - `curl -s localhost:8000/api/offers/1` → 400.
  - `curl -N -X POST -H "X-Org-Id: <id>" -H "Content-Type: application/json" -d '{"brief": ...}' localhost:8000/api/briefs/run`
    → events arrive one by one, the last with `"result_id":1`.
  - Open `http://localhost:8000/docs` and confirm all 37 operations are listed.
- [ ] **Step 5:** Update the saved plan file if anything changed during the build. Tick
  #2's "What to build" and "Acceptance criteria" boxes that pass (targeted `gh issue edit`).
- [ ] **Step 6:** `git push -u origin be/2-schemas-stubs`; `gh pr create` with `Closes #2`,
  the acceptance criteria ticked with how each was checked, the spec and plan paths, and the
  shared-files box ticked ("Marcu was told in person: `schemas.py`, `contracts/`"). In the
  PR body, list for Dev 2: `X-Org-Id` rules (400/404), SSE is `POST` + `fetch` with
  `data:`-only events ending at `result_id`, uploads are multipart, mocks are labelled
  `(mock)`, the two OAuth routes need no header.
- [ ] **Step 7:** `gh pr checks --watch`. When `backend`, `frontend` and `contract` are all
  green: `gh pr merge --squash`. If one is red, fix on the branch and push.

## Acceptance criteria → tasks

| AC (issue #2, in order) | Task | Proof |
|---|---|---|
| 1 Every row answers and validates; a test per route | 8, 9 | `test_contract.py` (37-operation completeness test) |
| 2 Four SSE stubs stream `step`/`status`/`detail`, last has the ID | 9 | `test_sse.py` |
| 3 Bodies come from `contracts/mocks/` | 6, 8 | response equals fixture; `test_mocks.py` |
| 4 `create_db` makes the 11 tables with `org_id` and `index_status` | 2 | `test_db.py`, script run |
| 5 `seed_org` counts equal the CSV rows; three own brands | 5 | `test_seed_org.py`, script run |
| 6 `watchlist.csv` optional | 5 | `test_seed_org.py` |
| 7 Seed writes only through `services/orgs.py`; second org test | 4, 5 | `test_orgs_service.py`, no-SQL test |
| 8 `GET /api/orgs` is real | 7 | `test_org_scope.py` |
| 9 Missing/unknown `X-Org-Id` → 4xx (as amended) | 7, 8, 9 | scope tests on every scoped case |
| 10 `pricing.yaml` has the seven keys and loads | 1 | `test_config.py` |
| 11 `pnpm check:types` passes, a type per response model | 9, 10 | OpenAPI test, `pnpm check:types` |
| 12 `pnpm check:be` passes | every task | `pnpm check` |

## Verification

1. `cd backend && uv run pytest -q` — all tests pass, including the 37-operation
   completeness test.
2. `pnpm check` from the repo root — backend, frontend and contract drift all green.
3. `uv run python -m scripts.create_db` and `uv run python -m scripts.seed_org` — the
   database file exists; creators 27, sponsors 68, three own brands; a second seed run
   changes no count.
4. `pnpm dev` + the curl calls in Task 10 Step 4 — real organization list, mock offer with
   the header, 400 without it, a live SSE stream.
5. CI on the pull request: `backend`, `frontend`, `contract` green before the squash merge.

## Changes during the build

Recorded as rulings while executing Tasks 3–10; the code is the source of truth.

- **Commit trailer:** Tasks 3–10 use `Co-Authored-By: Claude Opus 5.5`, the model that built them.
- **Task 4:** required CSV headers are `name` (creators) and `brand`, `category` (sponsors);
  other columns are optional. A sponsor row with an invalid tier or cooldown is skipped with
  `row N: <error>`. `active_cooldowns_count` is `0` until the creators issue (#52) computes it.
- **Task 6:** `creators.json` has 7 creators: the five roster creators stay `ready`, Radu
  Marin (watchlist) is `indexing` and a seventh watchlist creator, Elena Voicu (mock), is
  `failed`. The beach-party slot is in Pepsi's tier 2 and has Pepsi in `blocked_brands`; it
  is reconciled by `available_from` 2027-01-02, the day after Anda's Coca-Cola cooldown
  ends. Analyze-URL steps: `fetch_metadata`, `fetch_transcript`, `detect_audio_mentions`,
  `build_contact_sheet`, `detect_visual_brands`, `save_exposures`; radar build steps:
  `build_synthetic_brief` then the inbound steps.
- **Task 7:** the lifespan is typed `AsyncGenerator[None]` (pyright strict flags
  `AsyncIterator` with `@asynccontextmanager` as deprecated).
- **Task 8:** the `cast` form field of `POST /api/productions` is a JSON string (default
  `"[]"`); the real handler validates it as `list[CastMemberInput]`.
- **Task 9:** `declared_operations()` reads `app.openapi()["paths"]`: FastAPI 0.168 keeps
  included routers nested, so `app.routes` does not list the `/api` routes. `test_sse.py`
  types responses with `httpx2.Response` (the dev dependency is `httpx2`).
- **Task 10:** `openapi-typescript` accepts the SSE operations but types their
  `text/event-stream` body as `unknown`; the frontend reads events as
  `components["schemas"]["RunEvent"]` / `["AnalyzeUrlEvent"]`. README gained the
  `seed_org` command under "Start".
