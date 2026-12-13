"""SQLite schema and connection. Every row belongs to one organization, directly or
through its creator or production (plan: Organizations and setup)."""

import csv
import logging
import sqlite3
from pathlib import Path

from app.config import SEED_DIR, db_path

log = logging.getLogger(__name__)

TABLES: tuple[str, ...] = (
    "organizations",
    "entities",
    "creators",
    "platform_connections",
    "content_items",
    "brand_exposures",
    "sponsor_catalog",
    "productions",
    "placement_slots",
    "campaigns",
    "opportunities",
    "offers",
    "offer_events",
    "slot_releases",
    "own_assets",
    "watch_candidates",
    "watch_reasons",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS organizations (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    pricing_rules_json TEXT
);

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    UNIQUE (org_id, name)
);

CREATE TABLE IF NOT EXISTS creators (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    entity_id INTEGER REFERENCES entities(id),
    name TEXT NOT NULL,
    is_roster INTEGER NOT NULL DEFAULT 1,
    youtube_channel_id TEXT,
    youtube_handle TEXT,
    tiktok_handle TEXT,
    instagram_handle TEXT,
    avatar_url TEXT,
    notes TEXT,
    median_views_10 INTEGER,
    comments_to_views REAL,
    default_cpm_eur REAL,
    audience_age_json TEXT,
    diaspora_json TEXT,
    audience_source TEXT,
    verified_audience_json TEXT,
    estimated_audience_json TEXT,
    tone_summary TEXT,
    index_status TEXT NOT NULL DEFAULT 'pending',
    index_error TEXT,
    created_at TEXT NOT NULL,
    is_premium INTEGER NOT NULL DEFAULT 0,
    base_fee_eur REAL,
    refused_categories_json TEXT NOT NULL DEFAULT '[]',
    instagram_followers INTEGER,
    category_factors_json TEXT NOT NULL DEFAULT '{}',
    content_profile TEXT,
    UNIQUE (org_id, name)
);

CREATE TABLE IF NOT EXISTS platform_connections (
    id INTEGER PRIMARY KEY,
    creator_id INTEGER NOT NULL REFERENCES creators(id),
    platform TEXT NOT NULL,
    connected_by TEXT,
    token_ref TEXT,
    scopes TEXT,
    connected_at TEXT,
    last_sync TEXT,
    revoked INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    org_id INTEGER NOT NULL,
    creator_id INTEGER NOT NULL,
    nonce_hash TEXT NOT NULL,
    expires_at REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS future_star_runs (
    org_id INTEGER PRIMARY KEY REFERENCES organizations(id),
    ran_at TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS star_prospects (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    platform TEXT NOT NULL,
    youtube_channel_id TEXT,
    youtube_handle TEXT,
    tiktok_handle TEXT,
    instagram_handle TEXT,
    avatar_url TEXT,
    followers INTEGER,
    country TEXT,
    status TEXT NOT NULL DEFAULT 'new',
    note TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    growth_pct REAL,
    growth_months INTEGER
);

CREATE TABLE IF NOT EXISTS star_prospect_reasons (
    id INTEGER PRIMARY KEY,
    prospect_id INTEGER NOT NULL REFERENCES star_prospects(id),
    source TEXT NOT NULL,
    subject TEXT NOT NULL,
    evidence_url TEXT NOT NULL,
    seen_on TEXT NOT NULL,
    UNIQUE (prospect_id, source, subject)
);

CREATE TABLE IF NOT EXISTS star_prospect_checks (
    id INTEGER PRIMARY KEY,
    prospect_id INTEGER NOT NULL UNIQUE REFERENCES star_prospects(id),
    checked_at TEXT NOT NULL,
    found INTEGER NOT NULL,
    private INTEGER NOT NULL,
    followers INTEGER,
    account_kind TEXT,
    account_kind_reason TEXT,
    romanian INTEGER,
    romanian_reason TEXT,
    content_style TEXT,
    content_style_reason TEXT,
    ad_risks_json TEXT,
    ad_risks_reason TEXT,
    posts_json TEXT NOT NULL DEFAULT '[]',
    screenshot_rel TEXT
);

CREATE TABLE IF NOT EXISTS content_items (
    id INTEGER PRIMARY KEY,
    creator_id INTEGER NOT NULL REFERENCES creators(id),
    platform TEXT NOT NULL,
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT,
    caption TEXT,
    posted_at TEXT,
    views INTEGER,
    comments_count INTEGER,
    transcript_summary TEXT,
    contact_sheet_path TEXT,
    cover_image_url TEXT,
    is_sponsored INTEGER NOT NULL DEFAULT 0,
    hashtags_json TEXT NOT NULL DEFAULT '[]',
    is_story INTEGER NOT NULL DEFAULT 0,
    ad_decision TEXT,
    ad_reason TEXT,
    ad_brand TEXT,
    captured_at TEXT,
    UNIQUE (creator_id, platform, external_id)
);

CREATE TABLE IF NOT EXISTS brand_exposures (
    id INTEGER PRIMARY KEY,
    creator_id INTEGER NOT NULL REFERENCES creators(id),
    content_item_id INTEGER REFERENCES content_items(id),
    brand TEXT NOT NULL,
    category TEXT NOT NULL,
    exposure_type TEXT NOT NULL,
    severity TEXT,
    timestamp_sec INTEGER,
    evidence_url TEXT,
    evidence_frame_path TEXT,
    matched_text TEXT,
    confidence REAL,
    posted_at TEXT NOT NULL,
    in_catalog INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS sponsor_catalog (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    brand TEXT NOT NULL,
    category TEXT NOT NULL,
    competitors_json TEXT NOT NULL DEFAULT '[]',
    adjacent_categories_json TEXT NOT NULL DEFAULT '[]',
    cooldown_days INTEGER NOT NULL DEFAULT 60,
    budget_tier TEXT NOT NULL DEFAULT 'mid',
    age_restriction TEXT,
    is_ecosystem_partner INTEGER NOT NULL DEFAULT 0,
    name_variants_json TEXT NOT NULL DEFAULT '[]',
    target_audience TEXT,
    notes TEXT,
    added_by_user INTEGER NOT NULL DEFAULT 0,
    UNIQUE (org_id, brand)
);

CREATE TABLE IF NOT EXISTS productions (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    entity_id INTEGER REFERENCES entities(id),
    title TEXT NOT NULL,
    type TEXT NOT NULL,
    budget_eur REAL NOT NULL,
    cast_json TEXT NOT NULL DEFAULT '[]',
    raw_text TEXT,
    created_at TEXT NOT NULL,
    analysis_status TEXT NOT NULL DEFAULT 'ready',
    analysis_events_json TEXT NOT NULL DEFAULT '[]',
    analysis_error TEXT,
    analysis_started_at TEXT,
    analysis_refresh INTEGER NOT NULL DEFAULT 0,
    type_source TEXT NOT NULL DEFAULT 'user',
    cast_dismissed_json TEXT NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS placement_slots (
    id INTEGER PRIMARY KEY,
    production_id INTEGER NOT NULL REFERENCES productions(id),
    scene_number INTEGER NOT NULL,
    scene_heading TEXT NOT NULL,
    category TEXT NOT NULL,
    integration_level TEXT,
    character TEXT,
    fit_score INTEGER,
    fit_reason TEXT,
    safety_flag INTEGER NOT NULL DEFAULT 0,
    safety_reason TEXT,
    value_eur REAL NOT NULL,
    source_lines_json TEXT NOT NULL DEFAULT '[]',
    suggested_brands_json TEXT NOT NULL DEFAULT '[]',
    blocked_brands_json TEXT NOT NULL DEFAULT '[]',
    rewrites_json TEXT,
    preview_paths_json TEXT NOT NULL DEFAULT '[]',
    is_internal INTEGER NOT NULL DEFAULT 0,
    internal_kind TEXT,
    status TEXT NOT NULL DEFAULT 'draft',
    available_from TEXT,
    available_to TEXT,
    offer_ids_json TEXT NOT NULL DEFAULT '[]',
    price_edited INTEGER NOT NULL DEFAULT 0
);

-- The highest slot ID ever handed out by an analysis: `placement_slots.id` has no AUTOINCREMENT
-- (a migration of a live table), so a re-analysis numbers new slots above this and a stale
-- client never meets its old ID on a different spot.
CREATE TABLE IF NOT EXISTS slot_id_floor (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_id INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS campaigns (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    brand TEXT NOT NULL,
    category TEXT,
    creator_ids_json TEXT NOT NULL DEFAULT '[]',
    first_seen TEXT,
    last_seen TEXT,
    total_views INTEGER,
    est_spend_eur REAL,
    angle_summary TEXT,
    key_messages_json TEXT NOT NULL DEFAULT '[]',
    exposure_ids_json TEXT NOT NULL DEFAULT '[]',
    creators_json TEXT NOT NULL DEFAULT '[]',
    is_current INTEGER NOT NULL DEFAULT 1,
    views_estimated INTEGER NOT NULL DEFAULT 0,
    spend_is_floor INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS brand_contacts (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    brand TEXT NOT NULL,
    handles_json TEXT NOT NULL DEFAULT '[]',
    value TEXT NOT NULL,
    kind TEXT NOT NULL,
    source_url TEXT NOT NULL,
    found_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unverified',
    channel TEXT NOT NULL DEFAULT '',
    UNIQUE (org_id, brand, value)
);

CREATE TABLE IF NOT EXISTS brand_outreach (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    brand TEXT NOT NULL,
    channel TEXT NOT NULL,
    contact_id INTEGER,
    offer_id INTEGER,
    campaign_id INTEGER,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- A rep dismissed an unconfirmed lead's item (#161). Its own table: the Chrome re-import
-- overwrites `content_items.ad_decision`, so a flag there would bring the lead back.
CREATE TABLE IF NOT EXISTS lead_dismissals (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    content_item_id INTEGER NOT NULL REFERENCES content_items(id),
    dismissed_at TEXT NOT NULL,
    UNIQUE (org_id, content_item_id)
);

CREATE TABLE IF NOT EXISTS catalog_suggestions (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    brand TEXT NOT NULL,
    category TEXT,
    competitors_json TEXT NOT NULL DEFAULT '[]',
    name_variants_json TEXT NOT NULL DEFAULT '[]',
    reason TEXT,
    source TEXT NOT NULL,
    suggested_at TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    UNIQUE (org_id, brand)
);

CREATE TABLE IF NOT EXISTS opportunities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
    brand TEXT NOT NULL,
    category TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 0,
    budget_tier TEXT NOT NULL DEFAULT 'mid',
    score REAL NOT NULL,
    why_now TEXT NOT NULL,
    est_budget_eur REAL NOT NULL,
    campaign_brand_is_partner INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'competitor',
    score_parts_json TEXT NOT NULL DEFAULT '[]',
    UNIQUE (campaign_id, brand)
);

CREATE TABLE IF NOT EXISTS offers (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    source TEXT NOT NULL,
    brand TEXT NOT NULL,
    category TEXT NOT NULL,
    competitors_json TEXT NOT NULL DEFAULT '[]',
    cooldown_days INTEGER NOT NULL DEFAULT 60,
    excluded_json TEXT NOT NULL DEFAULT '[]',
    source_campaign_id INTEGER REFERENCES campaigns(id),
    parsed_brief_json TEXT,
    tier1_json TEXT,
    tier2_json TEXT,
    total_eur REAL,
    share_token TEXT UNIQUE,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    edits_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT,
    archived_at TEXT,
    selection_note TEXT,
    terms_json TEXT NOT NULL DEFAULT '{}',
    answer_json TEXT,
    landing_url TEXT
);

-- The last proof run on each included creator's published post of a Won deal (#131): a check
-- again replaces it.
CREATE TABLE IF NOT EXISTS proof_reports (
    offer_id INTEGER NOT NULL REFERENCES offers(id),
    creator_id INTEGER NOT NULL,
    url TEXT NOT NULL,
    report_json TEXT NOT NULL,
    checked_at TEXT NOT NULL,
    PRIMARY KEY (offer_id, creator_id)
);

-- A deal's activity. The "built" event is not stored: it comes from the offer itself.
CREATE TABLE IF NOT EXISTS offer_events (
    id INTEGER PRIMARY KEY,
    offer_id INTEGER NOT NULL REFERENCES offers(id),
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT NOT NULL
);

-- A hold ended by hand in the Vault: the deal stays Sent or Won and no longer holds the slot.
-- `slot_id` has no foreign key: a released slot can leave the Vault and be deleted by a new
-- analysis while its deal is still Sent. `holds.sync_slot_statuses` removes a deal's rows
-- once it is no longer Sent or Won.
CREATE TABLE IF NOT EXISTS slot_releases (
    slot_id INTEGER NOT NULL,
    offer_id INTEGER NOT NULL REFERENCES offers(id),
    released_at TEXT NOT NULL,
    PRIMARY KEY (slot_id, offer_id)
);

-- The organization's own assets the Vault sells (#138): events it runs and catalog tracks.
-- `key` is the id saved offers carry in Tier 2: a festival imported from
-- internal_assets.yaml keeps its yaml id, an asset made in the app gets `asset-<id>`.
CREATE TABLE IF NOT EXISTS own_assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,  -- never reused: a deleted asset's key stays dead
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    key TEXT NOT NULL,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    price_eur REAL NOT NULL,
    partners_json TEXT NOT NULL DEFAULT '[]',
    content_item_id INTEGER REFERENCES content_items(id),
    creator_id INTEGER REFERENCES creators(id),
    theme TEXT,
    categories_json TEXT NOT NULL DEFAULT '[]',
    categories_source TEXT NOT NULL DEFAULT 'none',
    category_reasons_json TEXT NOT NULL DEFAULT '{}',  -- category → why the song suits it
    created_at TEXT NOT NULL,
    UNIQUE (org_id, key)
);

CREATE TABLE IF NOT EXISTS watch_candidates (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    name TEXT NOT NULL,
    platform TEXT NOT NULL,
    youtube_channel_id TEXT,
    youtube_handle TEXT,
    tiktok_handle TEXT,
    instagram_handle TEXT,
    avatar_url TEXT,
    status TEXT NOT NULL DEFAULT 'candidate',
    creator_id INTEGER REFERENCES creators(id),
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_reasons (
    id INTEGER PRIMARY KEY,
    candidate_id INTEGER NOT NULL REFERENCES watch_candidates(id),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),
    subject TEXT NOT NULL,
    text TEXT NOT NULL CHECK (length(trim(text)) > 0),
    evidence_url TEXT NOT NULL CHECK (length(trim(evidence_url)) > 0),
    seen_on TEXT NOT NULL,
    UNIQUE (candidate_id, source, subject)
);

CREATE TABLE IF NOT EXISTS url_analyses (
    id INTEGER PRIMARY KEY,
    org_id INTEGER NOT NULL REFERENCES organizations(id),
    url TEXT NOT NULL,
    platform TEXT NOT NULL,
    external_id TEXT NOT NULL,
    creator_id INTEGER REFERENCES creators(id),
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS voice_snippets (
    id TEXT PRIMARY KEY,
    creator_id INTEGER NOT NULL REFERENCES creators(id),
    content_item_id INTEGER NOT NULL REFERENCES content_items(id),
    start_sec INTEGER NOT NULL,
    text TEXT NOT NULL,
    rank INTEGER NOT NULL
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    """Open the database. `check_same_thread=False`: FastAPI may open a connection in one
    worker thread and use it in another within the same request."""
    conn = sqlite3.connect(path or db_path(), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Columns added after the first release. `CREATE TABLE IF NOT EXISTS` skips an existing
# table, so a database made earlier gets them through `ALTER TABLE` instead.
ADDED_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("content_items", "hashtags_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("brand_exposures", "detector", "TEXT"),
    ("brand_exposures", "in_catalog", "INTEGER NOT NULL DEFAULT 1"),
    ("offers", "category", "TEXT NOT NULL DEFAULT 'uncategorized'"),
    ("offers", "competitors_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("offers", "cooldown_days", "INTEGER NOT NULL DEFAULT 60"),
    ("offers", "excluded_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("offers", "source_campaign_id", "INTEGER REFERENCES campaigns(id)"),
    ("creators", "estimated_audience_json", "TEXT"),
    ("platform_connections", "last_error", "TEXT"),
    ("campaigns", "exposure_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("campaigns", "creators_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("campaigns", "is_current", "INTEGER NOT NULL DEFAULT 1"),
    ("placement_slots", "offer_ids_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("productions", "scenes_json", "TEXT"),
    ("placement_slots", "price_edited", "INTEGER NOT NULL DEFAULT 0"),
    ("creators", "is_premium", "INTEGER NOT NULL DEFAULT 0"),
    ("creators", "base_fee_eur", "REAL"),
    ("creators", "refused_categories_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("content_items", "is_story", "INTEGER NOT NULL DEFAULT 0"),
    ("opportunities", "kind", "TEXT NOT NULL DEFAULT 'competitor'"),
    ("creators", "instagram_followers", "INTEGER"),
    ("campaigns", "views_estimated", "INTEGER NOT NULL DEFAULT 0"),
    ("content_items", "ad_decision", "TEXT"),
    ("url_analyses", "poster_json", "TEXT"),  # who posted the analyzed video (#199)
    ("content_items", "ad_reason", "TEXT"),
    ("content_items", "ad_brand", "TEXT"),
    ("content_items", "captured_at", "TEXT"),
    ("opportunities", "score_parts_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("campaigns", "spend_is_floor", "INTEGER NOT NULL DEFAULT 0"),
    ("productions", "analysis_status", "TEXT NOT NULL DEFAULT 'ready'"),
    ("productions", "analysis_events_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("productions", "analysis_error", "TEXT"),
    ("productions", "analysis_started_at", "TEXT"),
    ("productions", "analysis_refresh", "INTEGER NOT NULL DEFAULT 0"),
    ("productions", "type_source", "TEXT NOT NULL DEFAULT 'user'"),
    ("productions", "cast_dismissed_json", "TEXT NOT NULL DEFAULT '[]'"),
    ("creators", "category_factors_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("organizations", "pricing_rules_json", "TEXT"),
    ("offers", "status", "TEXT NOT NULL DEFAULT 'draft'"),
    ("offers", "edits_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("offers", "updated_at", "TEXT"),
    ("offers", "archived_at", "TEXT"),
    ("placement_slots", "asset_key", "TEXT"),
    ("own_assets", "category_reasons_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("star_prospects", "growth_pct", "REAL"),
    ("star_prospects", "growth_months", "INTEGER"),
    ("creators", "content_profile", "TEXT"),
    ("offers", "selection_note", "TEXT"),
    ("offers", "terms_json", "TEXT NOT NULL DEFAULT '{}'"),
    ("offers", "answer_json", "TEXT"),
    ("offers", "landing_url", "TEXT"),
    ("sponsor_catalog", "added_by_user", "INTEGER NOT NULL DEFAULT 0"),
    ("brand_contacts", "channel", "TEXT NOT NULL DEFAULT ''"),
    ("star_prospect_checks", "content_style", "TEXT"),
    ("star_prospect_checks", "content_style_reason", "TEXT"),
    ("star_prospect_checks", "ad_risks_json", "TEXT"),
    ("star_prospect_checks", "ad_risks_reason", "TEXT"),
    ("placement_slots", "still_path", "TEXT"),
)

# Created after `_ensure_columns`, because they may index an added column.
INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_exposure_detector"
    " ON brand_exposures (content_item_id, brand, detector)",
    "CREATE INDEX IF NOT EXISTS ix_voice_snippets_creator ON voice_snippets (creator_id)",
    "CREATE INDEX IF NOT EXISTS ix_brand_outreach_org ON brand_outreach (org_id, created_at)",
    # One track per video and organization, also under two simultaneous adds (#138).
    "CREATE UNIQUE INDEX IF NOT EXISTS ux_own_assets_video"
    " ON own_assets (org_id, content_item_id) WHERE content_item_id IS NOT NULL",
)


def _ensure_columns(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """Adds the missing `ADDED_COLUMNS`; returns the (table, column) pairs it added."""
    added: set[tuple[str, str]] = set()
    for table, column, ddl in ADDED_COLUMNS:
        existing = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if existing and column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
            added.add((table, column))
    return added


def _backfill_added_by_user(conn: sqlite3.Connection) -> None:
    """Runs once, when `sponsor_catalog.added_by_user` is added to an older database (#182):
    a catalog brand that is not in `seed/brands.csv` was added by a user, so it is marked."""
    from app.services.orgs import brand_key  # the service imports this module

    seed = SEED_DIR / "brands.csv"
    if not seed.is_file():
        return
    with seed.open(encoding="utf-8", newline="") as f:
        seeded = {brand_key(row.get("brand") or "") for row in csv.DictReader(f)} - {""}
    marked = [
        (r[0], r[1], r[2])
        for r in conn.execute("SELECT id, org_id, brand FROM sponsor_catalog").fetchall()
        if brand_key(r[2]) not in seeded
    ]
    conn.executemany(
        "UPDATE sponsor_catalog SET added_by_user = 1 WHERE id = ?", [(m[0],) for m in marked]
    )
    for _, org_id, brand in marked:
        log.info("added_by_user backfill: org %s, %s", org_id, brand)


def _ensure_autoincrement(conn: sqlite3.Connection) -> None:
    """An `own_assets` table made before its id was AUTOINCREMENT hands a deleted asset's id
    (and so its `asset-<id>` key) to the next asset: rebuild it with the rows kept."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'own_assets'"
    ).fetchone()
    if row is None or "AUTOINCREMENT" in row[0].upper():
        return
    columns = ", ".join(r[1] for r in conn.execute("PRAGMA table_info(own_assets)"))
    ddl: str = row[0].replace("id INTEGER PRIMARY KEY", "id INTEGER PRIMARY KEY AUTOINCREMENT", 1)
    conn.execute("ALTER TABLE own_assets RENAME TO own_assets_old")
    conn.execute(ddl)
    conn.execute(f"INSERT INTO own_assets ({columns}) SELECT {columns} FROM own_assets_old")
    conn.execute("DROP TABLE own_assets_old")


_OLD_REASON_KEY = "UNIQUE (prospect_id, source, subject, evidence_url)"


def _ensure_reason_key(conn: sqlite3.Connection) -> None:
    """A `star_prospect_reasons` table made when a reason was one per post (unique with its
    `evidence_url`) breaks discovery, which keeps one reason per source and subject: rebuild it
    with the newest row of each (prospect, source, subject) kept."""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'star_prospect_reasons'"
    ).fetchone()
    if row is None or _OLD_REASON_KEY not in row[0]:
        return
    conn.execute("ALTER TABLE star_prospect_reasons RENAME TO star_prospect_reasons_old")
    conn.execute(
        "CREATE TABLE star_prospect_reasons (id INTEGER PRIMARY KEY,"
        " prospect_id INTEGER NOT NULL REFERENCES star_prospects(id), source TEXT NOT NULL,"
        " subject TEXT NOT NULL, evidence_url TEXT NOT NULL, seen_on TEXT NOT NULL,"
        " UNIQUE (prospect_id, source, subject))"
    )
    conn.execute(
        "INSERT INTO star_prospect_reasons (id, prospect_id, source, subject, evidence_url,"
        " seen_on) SELECT id, prospect_id, source, subject, evidence_url, seen_on FROM ("
        " SELECT *, ROW_NUMBER() OVER (PARTITION BY prospect_id, source, subject"
        " ORDER BY seen_on DESC, id DESC) AS n FROM star_prospect_reasons_old) WHERE n = 1"
    )
    conn.execute("DROP TABLE star_prospect_reasons_old")


def _backfill_base_fees(conn: sqlite3.Connection) -> None:
    """Every creator is priced from a base fee: a creator still on views × CPM (not premium,
    or no fee above 0) with indexed views gets their current price as a base fee, in whole
    euros, and turns premium. Runs on every start; a creator with a base fee is never touched."""
    from app.services.pricing import starting_fee  # the service imports the config

    rows = conn.execute(
        "SELECT id, median_views_10, default_cpm_eur FROM creators"
        " WHERE (is_premium = 0 OR base_fee_eur IS NULL OR base_fee_eur <= 0)"
        " AND median_views_10 IS NOT NULL"
    ).fetchall()
    conn.executemany(
        "UPDATE creators SET is_premium = 1, base_fee_eur = ? WHERE id = ?",
        [(starting_fee(r[1], r[2]), r[0]) for r in rows],
    )


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
        ).fetchone()
        is not None
    )


def _backfill_contact_channels(conn: sqlite3.Connection) -> None:
    """Contacts stored before `channel` existed (#160) get it from their value."""
    from app.services.brand_contacts import contact_channel  # the service imports this module

    rows = conn.execute("SELECT id, value FROM brand_contacts WHERE channel = ''").fetchall()
    for contact_id, value in rows:
        conn.execute(
            "UPDATE brand_contacts SET channel = ? WHERE id = ?",
            (contact_channel(value), contact_id),
        )


def create_tables(conn: sqlite3.Connection) -> None:
    """Creates what is missing. The first time it creates `own_assets`, it imports the events
    of `internal_assets.yaml` (#138); after that the app is their only editor, so an event
    deleted in the app stays deleted."""
    import_assets = not _has_table(conn, "own_assets")
    conn.executescript(SCHEMA)
    added = _ensure_columns(conn)
    if ("sponsor_catalog", "added_by_user") in added:
        _backfill_added_by_user(conn)
    _ensure_autoincrement(conn)
    _ensure_reason_key(conn)
    _backfill_contact_channels(conn)
    _backfill_base_fees(conn)
    for ddl in INDEXES:
        conn.execute(ddl)
    if import_assets:
        from app.services.own_assets import import_config  # the service imports this module

        import_config(conn)
    conn.commit()
