# #165 Radar R8: "Ads this week" wall (design)

Branch `fe/165-ads-this-week`, based on `fe/158-radar-real-numbers` (PR #186).

## Problem

A rep wants one place to see which brands pay outside creators right now. Today the paid
posts and stories are only visible inside the campaign cards, grouped by brand. The issue asks
for a Radar tab with one timeline of every outside creator's paid posts and stories of the
last 7 days (screenshot, creator, brand, label), a platform and category filter, counts at the
top (ads this week, brands, creators, brands with a contact), and a tap that opens the
item's campaign card, where "Pitch this brand" (the `same_brand` opportunity) already lives.

## Real data (copy of `data/deal_os.db`, 2026-12-13)

- Outside creators (`is_roster = 0`) have 25 `paid_ad` exposures posted in the last 8
  calendar days: 19 brands, 9 creators. Every one has an `evidence_frame_path` (TikTok,
  Instagram post and story screenshots), and every one is in a current campaign.
- YouTube paid rows of outside creators have no frame (none fall in the window today).
- `posted_at` mixes formats (`...000Z`, `+00:00`, `Z`), so the window and the order are
  computed in Python on parsed values, not with SQL string compares.

## Approach

### Backend

- New service `backend/app/services/ad_wall.py`:
  `list_ad_wall(conn, org_id, today, media_base) -> list[AdWallItem]`.
  - Rows: `EXPOSURE_SELECT` + `WHERE c.org_id = ? AND c.is_roster = 0 AND
    b.exposure_type = 'paid_ad'`.
  - Window: `AD_WALL_DAYS = 7`. A row is in when `0 <= (today - local_day(posted_at)).days
    < 7`: today and the 6 days before it, in local time (the same `local_day` the leads and
    cooldowns use). Future dates are out.
  - Order: newest `posted_at` first (parsed with `datetime.fromisoformat`), then id desc.
  - `campaign_id`: from one read of the org's current campaigns (`exposure_ids_json`),
    mapped exposure id to campaign id. `None` when no current campaign holds the row
    (before the first scan, or a row ingested after the last scan).
  - `brand_has_contact`: `best_contact(conn, org_id, brand) is not None`, memoized per
    brand within the call.
- Schema (`backend/app/models/schemas.py`), a response model:

  ```python
  class AdWallItem(BaseModel):
      exposure: Exposure          # screenshot = exposure.evidence_frame_url
      campaign_id: int | None     # the current campaign that holds it
      brand_has_contact: bool     # a usable brand contact exists
  ```

- Endpoint in `backend/app/api/radar.py`: `GET /api/radar/ads-this-week`,
  `response_model=list[AdWallItem]`, read only, no LLM, no external call.
- `pnpm types` regenerates `contracts/openapi.json` and `frontend/lib/types.ts`;
  `contracts/mocks/ads_this_week.json` is a fixture for frontend tests only.

The counts are not sent by the backend: the frontend counts the filtered list, so the four
numbers always match what the wall shows. They are plain counts, no euro figure.

### Frontend

- `frontend/lib/adWall.ts` (pure, tested): `AdWallItem` type, `filterWall(items,
  platform, category)`, `wallCounts(items)` (ads, distinct brands case-folded, distinct
  creator ids, distinct brands with `brand_has_contact`), `wallFilters(items)` (platforms and
  categories present this week, sorted), `adLabel(item)` ("Paid post" / "Paid story").
- `RadarTabs.tsx`: a third tab "Ads this week" at `/radar?tab=ads`. It passes the
  `platform` and `category` params (unknown values fall back to "All").
- `components/radar/AdsWall.tsx` (server component, like `RadarFeed`): fetches the list,
  then renders
  1. counts row: a `<dl>` with four stats (Ads this week, Brands, Creators, Brands with a
     contact), tabular numbers;
  2. two filter groups (Platform, Category) as link chips (`aria-current` on the active one,
     `min-h-11`), each link keeps the other filter;
  3. the timeline: a responsive grid, newest first. Each card: screenshot (`<img>` with
     fixed aspect ratio, `object-cover`, `alt` "Screenshot: <creator>'s paid <post|story>
     for <brand>"), creator name, brand, label chip, platform and posted date.
  4. Empty states: "No paid posts or stories from outside creators in the last 7 days." and,
     with a filter, "Nothing matches this filter." with a link to clear it. A failed request
     shows `LoadError`.
- Tap: the whole card is one `<Link>` to `/radar?campaign=<id>` (Campaigns tab), with an
  `aria-label` that names brand, creator, label and date, and a visible focus ring. A card
  with `campaign_id: null` is not a link and says "Not in a campaign yet: run a scan."
- Campaign focus: `RadarTabs` passes `campaign` to `RadarFeed`, which gives that
  `CampaignCard` `id="campaign-<id>"`, `tabIndex={-1}` and a highlight ring. A small client
  component `FocusCampaign` scrolls it into view and moves focus to it on mount, so keyboard
  and screen-reader users land on the card that holds "Pitch this brand".
- Style follows the Radar cards (`rounded-xl border bg-card`, `text-sm`, muted meta). Design
  with the apple-hig-expert rules (44 px targets, clear hierarchy, contrast), then run
  `/impeccable audit` on the tab and fix what it finds.

## Assumptions

1. "Last 7 days" is today plus the 6 days before it, in local time.
2. Outside creator = `creators.is_roster = 0`. Only `paid_ad` rows count; unconfirmed leads
   stay in the Campaigns tab.
3. The counts follow the active filter.
4. "Brands with a contact" uses the same `best_contact` rule as the campaign cards
   (opted-out and bounced contacts do not count).
5. A row without a frame shows a "No screenshot" placeholder and the post link; on today's
   data there is none.

## Rejected

- Campaign card in a dialog on the wall: needs the campaigns, opportunities and the build
  lock loaded a second time on this tab; the Campaigns tab already has all of it.
- Hash link (`/radar#campaign-<id>`) only: the feed streams in under `Suspense`, so the
  browser can scroll before the card exists, and focus does not move.
- Counts from the backend: they would not follow the filter without a second endpoint.
- Filters in the API: the week has tens of rows; filtering the fetched list keeps one cached
  response and no extra contract surface.
- Reusing `campaign_window_days` from pricing config: that is the campaign window, not
  "this week"; the issue fixes 7 days.
