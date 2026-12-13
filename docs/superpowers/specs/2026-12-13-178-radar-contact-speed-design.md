# #178 Radar feed: contact lookup speed (design)

## Problem

`GET /api/radar/opportunities` took about 50 s for org 1 after the overnight import (54
opportunities, 336 brand contacts), so the Market Radar screen and its Future Stars tab never
left the loading state.

Profile (in-process, 142 s): `best_contact` runs once per opportunity. For every contact row it
called `_keys`, which called `find_sponsor`, which re-read and re-parsed the whole
`sponsor_catalog`: 54 × 336 = 18,144 catalog reads and 1.9M `Sponsor` parses per request. The
remaining time went to `fold` / `brand_key`, re-run on the same few hundred names millions of
times.

## Approach

1. `orgs.catalog_by_id(conn, org_id)`: the catalog in id order, the order `match_sponsor`
   breaks clashes in. `find_sponsor` uses it, so its behaviour is unchanged.
2. `best_contact` reads the catalog once, passes it to `match_sponsor`, and works out each
   distinct contact brand's keys once per call.
3. `fold` and `brand_key` are pure functions of one string: `lru_cache(maxsize=8192)`.

No API, schema or matching-rule change. `/radar/leads` and the pitch preview use the same
`best_contact` and get faster too.

## Rejected

- Caching contacts or catalog across requests: needs invalidation on every catalog and contact
  write; not needed to reach the target.
- Indexing contacts by key in SQL: a schema change for a hackathon-sized table.
