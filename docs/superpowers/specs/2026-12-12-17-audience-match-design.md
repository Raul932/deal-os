# Audience estimates and the match score (issue #17): design

## Context: what #17 is and why

Today `match_creators` ranks creators only by engagement momentum: comments-to-views and posts per week. It knows nothing about who watches them. So an Ursus (beer, 18+) brief can pick a creator whose audience is mostly teenagers. #17 (Phase 2c, H8–H9, Gate G2) adds the audience signal that the plan's match score is built on:
`audience fit 0.40 + engagement momentum 0.25 + category affinity 0.20 + tone fit 0.15`. Category affinity and tone fit come in Phase 5 (#56).

## Decisions (Raul, 2026-12-12)

1. **Under-18 limit = a new brief field, with a catalog fallback.** `ParsedBrief.max_under18_share: float | None` (0–1). The parser reads it ("Audience under 18 must be below 10%" → 0.10). If the brief states none and the brand's catalog `age_restriction` starts with `18+ only` (beer, betting), the default `0.10` applies. "18+ for credit products" (banking) does not trigger it. This is a shared-file change (`schemas.py`, `contracts/`): **Raul tells Dev 2 before Task 1 lands.**
2. **No audience data → neutral 0.5 audience fit** in the match score. `score_parts.audience_fit` stays `None`, so the UI can say "no audience data". The under-18 filter only excludes on data: a creator with no audience is not excluded.
3. **Wiring = a separate audience step**, not inside `ingest_creator` (#52 is rewriting that code) and not at brief-run time (that would break the 60 s budget). An LLM failure never marks a creator's indexing as failed.

## My calls (correct me)

- **Score:** `match_score = round((0.40·fit + 0.25·momentum) / 0.65, 4)`, scaled by the weights in use today so it stays in 0–1. Phase 5 adds its two terms and the denominator becomes 1.0.
- **Audience fit** = (sum of age shares in the brief's target bands) × (sum of country shares in the brief's target countries). An empty target list or empty country shares makes that factor 1.0. Verified data (`verified_audience_json`, filled by #39) beats the estimate.
- **Over the limit:** the creator leaves the candidates and appears in `offer.excluded` as a Hard Block with a `Finding` that has no exposure, e.g. "Under-18 audience 34% (estimated, confidence 0.70) is above the brief's 10% limit". It is priced like the other exclusions. The plan's "weaker signal → Soft Warning" is left out: the AC demands nobody over the limit in Tier 1.
- **Storage:** a new column `creators.estimated_audience_json` holds the whole `Audience` (source `estimated`). `audience_age_json` and `diaspora_json` are also filled with the age and country shares. `audience_source = 'estimated'` unless a verified audience exists. `CreatorProfile.estimated_audience` / `verified_audience` are now read from these columns instead of `None`.
- **Chroma:** `PersistentClient` at `data_dir()/chroma`, collection `comments`, using Chroma's default local embedding model (downloaded once on first use; no API cost). Ids are YouTube comment ids, so a rerun upserts instead of duplicating. Metadata: `creator_id`, `video_id`, `rank`, `like_count`. Tests inject a fake embedding function.
- **Sample of 300:** the comments go round-robin across videos (every video's #1 comment, then every #2, …), with videos newest first, each comment cut to 300 characters. The sample is deterministic, so the LLM cache key repeats and a second run makes no call.
- **The estimate is validated in code:** a subclass of `AudienceEstimate` checks it (age keys ⊆ the four `AgeBand`s, shares in 0–1, sum within 0.95–1.05, country keys = ISO-2 or `OTHER`, confidence 0–1, sentiment −1..1). It is then normalised so the age shares sum to exactly 1. An invalid answer triggers `call_llm`'s one retry. `schemas.py` keeps `AudienceEstimate` as it is, and the prompt matches its float `confidence` and `sentiment` (the prep-pack draft used labels).
- **Comments disabled / video gone** (YouTube 403 `commentsDisabled`, 404): an empty comment list, cached, so a rerun makes no call. A creator with no comments gets no estimate.
- **PDF briefs:** PyMuPDF text. Both paths (text and PDF) collapse whitespace (`" ".join(text.split())`) before `parse_brief`, so the same brief gives the same LLM input and the same `ParsedBrief`. Text + file → text, then the PDF text. Non-PDF → 415, over 10 MB → 413, no text layer → 422. This normalisation and the new schema field change the parse cache keys: each recorded brief is parsed once more.
- **Comments only from YouTube** (`commentThreads.list`, 1 unit per video, never `search.list`). TikTok comments are out of scope.

## Non-goals

Category affinity, tone fit, transcripts (#56, #15); the Soft Warning for a weak under-18 signal; TikTok comments; verified audience OAuth (#39); a UI field for the limit (Dev 2's call).

## Acceptance criteria → tasks

| AC (issue #17) | Task |
|---|---|
| Chroma `comments` holds ≤ 100 top comments per video with `creator_id`; cached; a second run makes no API call | 3, 5 |
| An `AudienceEstimate` stored per creator with comments: ages sum to 1, confidence, countries, languages, sentiment, `audience_source = estimated`; aggregates only | 4, 5 |
| Unit test with hand-calculated audience fit; verified beats estimate; deterministic | 6 |
| Brief 4 (Ursus, 18+): nobody above the under-18 limit in Tier 1 | 1, 6, 7 |
| `POST /api/briefs/parse` with a PDF = same `ParsedBrief` as the pasted text | 2, 7 |
| AC-01: every roster and watchlist creator has 10 recent posts, Layer 1 over all | 7 |
| 10 random exposures hand-checked; written in the issue | 7 |
| Gate S2 brief still runs end to end, same Hard Block and matching totals | 7 |

