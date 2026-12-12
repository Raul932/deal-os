# Issue #96 · Future Stars: momentum and ad-friendliness — design

## Intent and why

The WBT founder asked for "future stars": outside creators who are blowing up, have
potential and are safe for advertising, so the group can sign them before rivals do. The
list is only useful if it can be trusted: a wrong "yes" (a fast-growing creator a brand
would walk away from) is the costly mistake, so a creator rated `no` never appears in the
recommended list, and every flag carries its proof.

## Goals

- Rank the org's outside creators (`is_roster = 0`) by a deterministic momentum score.
- Rate each one `yes` / `caution` / `no` for brand safety, every reason with evidence.
- Keep `no` creators in a separate not-recommended list, and creators with < 10 posts in a
  not-enough-data list.
- Stay inside the Gemini free tier (≈20 requests/day/model): one cached call per creator,
  a cap on creators checked per run.

## Non-goals

- Discovering outside creators (that is #92, still open) or a frontend screen.
- Writing `safety_risk` ledger rows (no detector writes them today; we only read them).
- Filling `content_items.transcript_summary` (nothing fills it today; we read it when set).

## Anti-goals

- A `no` creator in the recommended list, whatever its momentum.
- Any number in the response that the LLM produced.
- A roster creator in any list.
- A flag without a post URL and either a verified quote or a ledger row.

## Constraints

- `call_llm` (`backend/app/services/llm.py`): Pydantic-validated, one retry, `check=`
  hook rejects an answer (retry, not cached), disk cache under `data/cache/`.
- Safety window from `backend/app/services/severity.py` (`SAFETY_WINDOW_DAYS = 180`,
  `SAFETY_HARD_CONFIDENCE = 0.8`).
- `schemas.py` and `contracts/` are shared: Raul tells Marcu before the PR changes them;
  schema + `contracts/mocks/future_stars.json` land first; `pnpm types` regenerated.
- Real-data acceptance (Global Records watchlist) needs #92's outside creators.

## Approaches (decided)

- **A. Compute on GET**: one endpoint that computes and calls the LLM lazily. Rejected:
  a GET with side effects and LLM calls.
- **B. POST run + stored snapshot (picked by Raul)**: `POST /api/radar/future-stars/run`
  computes, checks and stores one snapshot per org; `GET /api/radar/future-stars` reads it.
- **C. Cache-only GET + separate POST check**: two calls for one action. Rejected.

## Decided rules

**Rating (Raul: "severe only")**
- `no`: a model flag with `severity = severe` (sexual content, hate, hard drugs, graphic
  violence), or a ledger `safety_risk` row with confidence ≥ 0.8 within 180 days.
- `caution`: a `mild` model flag (e.g. swearing), a `safety_risk` row < 0.8 within 180 days,
  a `paid_ad` in a restricted category (betting, beer) within 180 days, a creator not
  checked by the model this run (past the cap, or the model failed validation twice).
- `yes`: none of the above.
- Brands that already paid the creator (paid_ad outside restricted categories) are listed
  as reasons in favour; they never lift a rating.

## Design

**Momentum** (`backend/app/services/future_stars.py`, pure functions + one SQL read)
- Posts: the creator's main platform (most posts with a date and views; tie order
  youtube, tiktok, instagram), dated, with views, older than `min_post_age_days` (3: fresh
  posts are still collecting views), newest first. *(my call)*
- Fewer than `min_posts` (10) such posts → not-enough-data list, with the count.
- `growth = median(newest 5) / median(next 5) − 1`; previous median 0 → not enough data.
- Cadence: existing `posts_per_week` (`backend/app/services/creators.py`).
  Engagement: existing `creators.comments_to_views`.
- `score = w_growth·growth + w_cadence·min(ppw / cadence_target, 1) +
  w_engagement·min(ctv / engagement_target, 1)`, rounded to 4 places. Response also carries
  `growth_pct`, both medians, ppw and ctv so the founder sees why.
- Config in `backend/config/pricing.yaml` under `future_stars:` (window_posts 5, min_posts
  10, min_post_age_days 3, max_llm_creators 15, check_posts 20, weights growth 0.6 /
  cadence 0.2 / engagement 0.2, cadence_target_per_week 3, engagement_target 0.01,
  restricted_categories [betting, beer]); `FutureStarsConfig` in `backend/app/config.py`.

**Ad-friendliness**
- Ledger: `safety_risk` rows within 180 days and restricted `paid_ad` rows within 180 days
  (via `EXPOSURE_SELECT` in `creators.py`, so each carries post URL and exposure id).
- Model: prompt `backend/app/prompts/ad_friendliness.md`; the user text is one block per
  post (newest `check_posts`, all platforms): `[post_url]`, title, caption, hashtags,
  transcript summary when set. LLM-only schema `AdFriendlinessCheck {flags: [{post_url,
  quote, kind, severity: severe|mild}]}`: no numeric fields and no free text beyond the
  quote. `check=` rejects a flag whose post_url was not shown or whose quote (whitespace
  and case folded) is not in that post's text → `call_llm` retries; twice failed →
  creator unchecked (`caution`). Reason text is built in code from kind + post.
- Order: creators ranked by momentum; the model checks the top `max_llm_creators`
  that have enough data; the rest are `caution · not checked yet`.

**Run and storage**
- New table `future_star_runs (org_id PRIMARY KEY, ran_at, result_json)`; a run replaces the
  org's snapshot. GET with no run yet → empty lists, `ran_at = null`.
- `POST /api/radar/future-stars/run` → `FutureStars` (503 no key / demo cache miss, 502
  other LLM error, via `llm_http_errors`); `GET /api/radar/future-stars` → stored
  `FutureStars`. Both in `backend/app/api/radar.py`, org-scoped.
- Response `FutureStars {ran_at, recommended[], not_recommended[], not_enough_data[]}`;
  `FutureStar {creator: CreatorSummary, platform, momentum, rating, reasons[], in_favour[],
  model_checked}`; `AdReason {kind, level, text, post_url, quote, exposure_id, brand}`;
  `NotEnoughData {creator, posts_count, needed}`. Recommended = yes + caution by score.

## Left to the builder

Exact prompt wording, the flag `kind` list, SQL shape, test fixture helpers.
