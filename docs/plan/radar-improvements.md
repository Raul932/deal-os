# Market Radar (#114): what the real run showed, and what to improve

Written 2026-12-12 after the real-data runs (8 outside creators, 8 campaigns, 23
opportunities, 33 contacts, 7 unconfirmed leads).

## Why views and spend are unknown

- The "ads only" Chrome prompt writes `videoViewCount` and `commentsCount` as null for almost
  every Instagram item: photos have no public view count and the session skipped reel plays.
- The views estimate (followers × reach rate, PR #148) needs
  `data/imports/chrome/profiles/instagram.json`, which does not exist yet.
- Unknown views are `None`, never 0; the cards show "Views unknown". Spend = the creator
  price (CPM × the creator's `median_views_10`, or their median campaign-post views, or a fixed
  base fee). With none of these the spend is `None` (unknown), shown as unknown, not €0. In
  this run only campaigns with TikTok or YouTube views (Aqua Carpatica, Tefal) got a spend.
- **Fix:** run the follower backfill prompt; have the Instagram session write reel plays; for
  TikTok, write `playCount` (always public).

## Why the score is so low

- `score = campaign views / max views in the scan × budget-tier weight × e^(−days since last
  post / 14)` (`opportunity_score`, `app/graphs/radar.py`).
- Unknown views count as 0 in the score (`draft.total_views or 0`), so the score is 0. The max-views campaign (Tefal, 213k views) sets 100%, so everything else
  is relative to one campaign.
- **Improve:** score on signals that exist without views: number of paid posts, number of
  creators, recency, brand in catalog, contact found, budget tier. Keep views as one factor.
  Show the score parts on the card ("why 42%").

## Why few brand emails

- Big brands do not publish a marketing email: they publish a contact form, a phone line or
  a press address (Huawei, Samsung, Persil, Dove = contact-page URLs, kind `generic`).
- The contact rules forbid guessed addresses and LinkedIn, so the session can only use what
  the brand prints.
- **Improve:** look in more places: the Instagram business "Email" button (shown in the app,
  not always on the web), press/media pages, the agency that runs the brand's influencer
  campaigns (agency tagged in the post or credited in the press), the parent company's
  marketing or PR contact. Add `channel` (email / form / phone) so the card says "Contact
  form" instead of showing a bare URL. Rank email above form above phone.

## Why Build works poorly ("Pitch this brand" and "Counter-campaign")

Seen in the Borotalco build (offer 37):
- Budget is always the smallest step (€5,000): it comes from the estimated spend, which is
  unknown (`None`), and the counter budget falls back to the smallest step (`known_spend or
  0.0`). Fix the views first.
- Target audience is empty: `_counter_target` weights the outside creators' audience by their
  views (unknown) and watchlist creators have no audience data. The match then ranks the whole
  roster almost equally ("35 candidates", Tier 1 filled by price, not fit).
- Category fit is weak for new catalog brands (no adjacent categories, no brand factor).
- Progress text says "10 in Tier 1" and then "35 creators in Tier 1": the assemble step
  counts every listed creator, included or not. Confusing on stage.
- **Improve:** a minimum budget per budget tier when spend is unknown; target audience from
  the brand's category defaults when creators have no audience; use the campaign angle and
  key messages in the match (voice/tone fit); fix the Tier 1 count text; show "why this
  creator" on each pick.

## Other improvements

1. TikTok: the session found melekminca's #reclama posts only in discovery; export the posts
   too, so they reach the ledger.
2. Story capture time: keep `capturedAt` on the exposure (today it shows the posting date).
3. Unconfirmed leads: let a rep "confirm" a lead (moves it into the ledger with the rep as
   the source) or "dismiss" it; group a creator's story series into one item.
4. Brand guess: map handles to catalog brands automatically (e.g. `borotalco.ro` →
   Borotalco) using the contacts file `handles`, so catalog entries are not needed first.
5. Competitors: import `competitors_suggested.json` as catalog suggestions a rep approves,
   instead of adding catalog rows by hand.
6. Feed order: rank campaigns by score and recency; collapse old Tefal-style campaigns.
7. Pitch email: include the contact channel (form vs email) in the preview; a
   "copy to clipboard" for the form text. (The named-person notice is already in the preview
   on main: `with_notice(...)` in `backend/app/api/pitches.py`.)
8. Data sync: `data:push` is 310 MB, mostly `media/sheets`; push only the DB and frames for
   a quick share.
