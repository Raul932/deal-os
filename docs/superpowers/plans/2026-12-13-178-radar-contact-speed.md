# #178 Radar feed: contact lookup speed (plan)

Spec: `docs/superpowers/specs/2026-12-13-178-radar-contact-speed-design.md`

Planned and built in one session on the developer's instruction (the screen was blocked);
plan-mode approval was skipped for that reason.

1. Failing test `test_best_contact_reads_the_catalog_once` in `tests/test_brand_contacts.py`:
   31 contacts, at most one `sponsor_catalog` read per `best_contact` call. Before: 32 reads.
   → AC 1
2. `orgs.catalog_by_id`; `find_sponsor` uses it. → AC 3 (clash order kept)
3. `best_contact`: catalog read once, keys per distinct contact brand once. → AC 1, AC 2
4. `lru_cache` on `fold` and `brand_key`. → AC 2
5. Checks: `uv run pytest tests/test_brand_contacts.py tests/test_brand_contacts_api.py
   tests/test_orgs_service.py tests/test_radar_leads.py tests/test_radar_store.py
   tests/test_radar.py -q` (119 passed); ruff and pyright on the touched files.
6. Real data (copy of org 1's DB, 54 opportunities, 336 contacts): 142 s → 1.3 s in-process,
   response identical to the old code's (JSON compared). Live server: 1.2–3.5 s.
   → AC 2, AC 3
