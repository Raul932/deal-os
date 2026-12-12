# Claude-in-Chrome prompts for the Market Radar (#114)

One prompt per session. Each session uses its own Chrome profile. Targets and order:
`docs/plan/radar-targets.md`. File formats: `docs/superpowers/specs/2026-12-12-114-radar-brand-outreach-design.md`.

## Shared rules (pasted at the top of every prompt)

```
You collect public data with Claude in Chrome for the Deal OS Market Radar.

RULES
- Only use the Chrome browser you are connected to. Do not switch browsers. You are the only
  session using it.
- Do not log in, log out or change accounts. If a login wall blocks you, stop and tell me.
- Do not like, follow, comment, DM or react. Only read and take screenshots.
- Do not edit code and do not run git. Write only the files named below, under
  ROOT = C:\Users\Emanuel Marcu\Documents\Github\deal-os\data\imports
- JSON files are lists. When a file exists, read it and merge by the id named below; never
  delete existing items.
- Never invent a value. If you cannot see it, use null.
- Before collecting from a creator in the targets file, confirm the handle (name, blue tick,
  Romanian content). If it is wrong, find the right account; if you cannot, skip the creator
  and list it in your report.
- Skip any creator who is on our roster: backend\seed\creators.csv in
  C:\Users\Emanuel Marcu\Documents\Github\deal-os
- Targets and order: C:\Users\Emanuel Marcu\Documents\Github\deal-os\docs\plan\radar-targets.md

FORMATS
Story item (stories\<platform>\<handle>.json under ROOT\chrome, merge by storyId):
{"storyId": "...", "url": "...", "takenAt": "ISO 8601 with offset", "capturedAt": "ISO 8601",
 "paidPartnershipLabel": true|false, "partnerBrand": "account in 'Paid partnership with X', no @, or null",
 "visibleText": "text on the story", "mentions": ["tagged accounts, no @"], "isVideo": true|false}
Story screenshot: ROOT\chrome\<platform>\screens\story-<storyId>.png (show the paid label if
there is one). No screenshot = do not write the item.

Discovery row (ROOT\chrome\discovery\<session>-<YYYY-MM-DD>.json, merge by post_url),
one per paid post by a creator NOT on our roster:
{"platform": "instagram|tiktok|youtube", "handle": "creator, no @", "display_name": "...",
 "brand": "brand as tagged or named", "brand_handle": "brand account, no @, or null",
 "brand_in_catalog": true|false|null, "post_url": "...", "posted_at": "YYYY-MM-DD",
 "disclosure": "the exact label or term you saw", "found_via": "brand|hashtag|artist"}

Paid = a platform paid label ("Paid partnership", "Parteneriat plătit", TikTok "Ad"/"Sponsored",
YouTube "Includes paid promotion") or a disclosure term from
backend\seed\disclosure_terms.csv. A brand only shown, with no label or term, is not paid:
do not write a discovery row for it.
```

## Session A: Instagram

```
<SHARED RULES>

YOUR JOB: Instagram, section 4 step 1 of the targets file.

1) STORIES, every Priority A creator, then B. Open the profile. If there is no story ring,
   skip to the next creator. Otherwise watch each story (pause it to read it) and write a
   story item + screenshot for EVERY story (paid or not; the backend decides).
   platform = instagram.
2) POSTS from the last 7 days of the same creators. For each post write an item to
   ROOT\apify\instagram\<handle>.json (merge by shortCode):
   {"shortCode", "url", "caption", "ownerUsername", "coauthors": [accounts], "hashtags": [no #],
    "timestamp": ISO, "videoViewCount": number|null, "commentsCount": number|null,
    "paidPartnershipLabel": true|false, "isSponsored": false}
   For a paid post also save ROOT\chrome\instagram\screens\<shortCode>.png showing the label,
   and write a discovery row (found_via "artist").
3) BRAND PAGES (once per day is enough): for the Priority A brands in section 2, open the
   brand's Tagged tab and its collab posts from the last 14 days. For every paid post by a
   creator not on our roster, write a discovery row (found_via "brand") and the screenshot
   ROOT\chrome\instagram\screens\<shortCode>.png.

Session name for the discovery file: ig.
REPORT at the end: per creator, stories seen / paid stories / paid posts; new creators found
on brand pages (handle, brand, count); handles you fixed or skipped.
```

## Session B: TikTok and YouTube

```
<SHARED RULES>

YOUR JOB: TikTok, then YouTube, section 4 step 2 of the targets file.

1) TIKTOK SEARCH: for each term in section 3 (disclosure terms, then brand + keyword
   terms, then seasonal), search TikTok, sort or filter by newest, and open the videos of the
   last 14 days. For each paid video by a creator not on our roster write a discovery row
   (found_via "hashtag") and a screenshot ROOT\chrome\tiktok\screens\<videoId>.png showing the
   label or the term.
2) TIKTOK CREATORS (Priority A/B with a TikTok handle): stories first if the profile shows
   a story ring (story item + screenshot, platform = tiktok), then videos of the last 7 days to
   ROOT\apify\tiktok\<handle>.json (merge by id):
   {"id", "webVideoUrl", "text", "hashtags": [{"name": "..."}], "createTimeISO",
    "playCount", "commentCount", "isSponsored": true|false, "authorMeta": {"name": "handle"},
    "videoMeta": {"coverUrl": null}}
   For a paid video also write a discovery row (found_via "artist") and the screenshot.
3) YOUTUBE: for the creators with a YouTube channel in section 1, open the 10 newest
   videos. Write ROOT\chrome\youtube\<handle without @, lower case>.json (merge by videoId):
   {"videoId", "url", "paidPromotion": true|false, "evidence": "what you saw",
    "collectedAt": ISO}
   For paidPromotion true, save ROOT\chrome\youtube\screens\<videoId>.png showing the label and
   write a discovery row (found_via "artist").

Session name for the discovery file: tt.
REPORT at the end: per search term, paid videos found; per creator, paid videos/stories;
new creators found (handle, brand, count); handles you fixed or skipped.
```

## Session C: brand contacts

```
<SHARED RULES>

YOUR JOB: one or more public business contacts for brands.

BRANDS: every brand in the discovery files ROOT\chrome\discovery\*.json (read them again
when you finish, new rows may have arrived), plus each of their competitors from
backend\seed\brands.csv. Start with the Priority A categories of the targets file.

For each brand, look in this order and stop when you have a good one:
1) the brand's own Romanian website: contact, press ("presă"), marketing, partnerships,
   "colaborări", "sponsorizări" pages;
2) the brand's Instagram business profile "Email" / "Contact" button;
3) the brand's agency page, if the brand names its agency.
A named person only if the company itself publishes the name with that role. Never use
LinkedIn. Never guess an address from a pattern. Never fill a form or send anything.

Write ROOT\chrome\contacts\brands.json (merge by brand + value):
{"brand": "name as in brands.csv, or as tagged", "handles": ["brand's Instagram/TikTok
 accounts, no @"], "value": "email, phone or contact-form URL", "kind": "generic|person|agency",
 "sourceUrl": "the page where you saw it", "foundAt": "YYYY-MM-DD"}

REPORT at the end: brands with a contact (and kind), brands with no public contact.
```
