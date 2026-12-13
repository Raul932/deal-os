# Claude-in-Chrome prompts for the Market Radar (#114), v2: ads only

One prompt per session. Each session uses its own Chrome profile. Targets and order:
`C:\Users\Emanuel Marcu\Documents\Github\deal-os\docs\plan\radar-targets.md`.

Change from v1: the session decides if a story or post is an ad BEFORE it saves anything.
Stories that are not ads are not saved. Screenshots are made only for ads.

## Shared rules (every session follows them)

```
You collect public data with Claude in Chrome for the Deal OS Market Radar.

RULES
- Only use the Chrome browser you are connected to. Do not switch browsers. You are the only
  session using it.
- Do not log in, log out or change accounts. If a login wall blocks you, stop and tell me.
- Do not like, follow, comment, DM or react. Only read and take screenshots.
- Do not edit code and do not run git. Write only the files named below, under
  ROOT = C:\Users\Emanuel Marcu\Documents\Github\deal-os\data\imports
- JSON files are lists. When a file exists, read it and merge by the id named below. Never
  delete existing items or files.
- Never invent a value. If you cannot see it, use null.
- Before collecting from a creator in the targets file, confirm the handle (name, blue tick,
  Romanian content). If it is wrong, find the right account. If you cannot, skip the creator
  and list it in your report.
- Skip any creator who is on our roster:
  C:\Users\Emanuel Marcu\Documents\Github\deal-os\backend\seed\creators.csv

AD DECISION (make it for every story and every post BEFORE you save anything)
- "paid": a platform label is visible:
    Instagram "Paid partnership" / "Parteneriat plătit";
    TikTok "Paid partnership" / "Ad" / "Sponsored" / "Conținut promoțional";
    YouTube "Includes paid promotion";
  or a disclosure term is visible in the text, caption or stickers:
    #ad, #reclama, #reclamă, #publicitate, #sponsorizat, #paidpartnership,
    "colaborare plătită", "parteneriat plătit", "colaborare comercială".
- "suspected": no label and no term, BUT a brand account is tagged or linked AND there is a
  promo signal: a discount code ("cod", "codul meu", "reducere"), a link sticker to a shop or
  brand page, a giveaway/concurs, or "link în bio" for a product.
- "none": everything else (a brand only visible in the background is "none").
Write the reason in "adReason": the label, term or signals you saw, short.

WHAT TO SAVE
                     | story                          | post / video
  "paid"             | item + screenshot              | item + screenshot + discovery row
  "suspected"        | item + screenshot              | item only
  "none"             | NOTHING (only count it)        | item only
Post items are saved for every post because the backend needs their views to price the
creator. They are small. Screenshots are what take space: ads only.

FORMATS
Story item (ROOT\chrome\stories\<platform>\<handle>.json, merge by storyId):
{"storyId": "...", "url": "...", "takenAt": "ISO 8601 with offset", "capturedAt": "ISO 8601",
 "paidPartnershipLabel": true|false,
 "partnerBrand": "account in 'Paid partnership with X', no @, or null",
 "visibleText": "text on the story", "mentions": ["tagged accounts, no @"],
 "isVideo": true|false, "adDecision": "paid|suspected", "adReason": "..."}
Story screenshot: ROOT\chrome\<platform>\screens\story-<storyId>.png. It must show the label,
the term or the promo signal. No screenshot = do not write the item.

Discovery row (ROOT\chrome\discovery\<session>-<YYYY-MM-DD>.json, merge by post_url),
only for "paid" posts and stories by a creator NOT on our roster:
{"platform": "instagram|tiktok|youtube", "handle": "creator, no @", "display_name": "...",
 "brand": "brand as tagged or named", "brand_handle": "brand account, no @, or null",
 "brand_in_catalog": true|false|null, "post_url": "...", "posted_at": "YYYY-MM-DD",
 "disclosure": "the exact label or term you saw", "found_via": "brand|hashtag|artist"}
(For a story, post_url = the story url.)

ORDER PER CREATOR: stories first (only if the profile shows a story ring; no ring = skip
stories), then posts of the last 7 days.
```

## Session A: Instagram

```
Follow the shared rules above.

YOUR JOB: Instagram. Session name for the discovery file: ig.

1) CREATORS: every Priority A creator of the targets file, then B.
   0) PROFILE: read the follower count in the profile header and merge it into
      ROOT\chrome\profiles\instagram.json (merge by handle):
      {"handle": "no @", "followers": number, "capturedAt": ISO}
      Write the exact number (Instagram shows "1.2M": write 1200000). The Radar uses it to
      estimate views when Instagram shows none.
   a) STORIES: open the profile. No story ring = skip to the posts. Otherwise pause each
      story, read it, make the ad decision, and save it only if "paid" or "suspected"
      (platform = instagram).
   b) POSTS (reels, carousels, photos) of the last 7 days. Make the ad decision for each
      and write an item to ROOT\apify\instagram\<handle>.json (merge by shortCode):
      {"shortCode", "url", "caption", "ownerUsername", "coauthors": [accounts],
       "hashtags": [no #], "timestamp": ISO, "videoViewCount": number|null,
       "videoPlayCount": number|null, "commentsCount": number|null,
       "paidPartnershipLabel": true|false,
      (write videoViewCount and commentsCount when Instagram shows them; for every reel,
      write videoPlayCount: the play count Instagram shows on the reel, as an exact number)
       "isSponsored": false, "adDecision": "paid|suspected|none", "adReason": "..."}
      For "paid": also ROOT\chrome\instagram\screens\<shortCode>.png showing the label, and
      a discovery row (found_via "artist").
2) BRAND PAGES (once per day): for the Priority A brands in section 2 of the targets file,
   open the brand's Tagged tab and its collab posts of the last 14 days. For every "paid"
   post by a creator not on our roster: discovery row (found_via "brand") and the screenshot.

REPORT at the end, per creator: stories seen / saved paid / saved suspected / skipped;
posts seen / paid / suspected. Then new creators found on brand pages (handle, brand,
count), and handles you fixed or skipped.
```

## Session B: TikTok and YouTube

```
Follow the shared rules above.

YOUR JOB: TikTok, then YouTube. Session name for the discovery file: tt.

1) TIKTOK SEARCH: for each term in section 3 of the targets file (disclosure terms, then
   brand + keyword terms, then seasonal), search TikTok, newest first, and open the videos
   of the last 14 days. For each "paid" video by a creator not on our roster: discovery row
   (found_via "hashtag") and ROOT\chrome\tiktok\screens\<videoId>.png showing the label or
   the term.
2) TIKTOK CREATORS (Priority A/B with a TikTok handle):
   a) STORIES: only if the profile shows a story ring. Same ad decision; save only
      "paid" or "suspected" (platform = tiktok).
   b) VIDEOS of the last 7 days. Ad decision for each, item to
      ROOT\apify\tiktok\<handle>.json (merge by id):
      {"id", "webVideoUrl", "text", "hashtags": [{"name": "..."}], "createTimeISO",
       "playCount", "commentCount", "isSponsored": true|false,
       (playCount is required whenever TikTok shows it: it is public on every video)
       "authorMeta": {"name": "handle"}, "videoMeta": {"coverUrl": null},
       "adDecision": "paid|suspected|none", "adReason": "..."}
      For "paid": also the screenshot and a discovery row (found_via "artist").
3) YOUTUBE: for the creators with a YouTube channel, open the 10 newest videos. Write
   ROOT\chrome\youtube\<handle without @, lower case>.json (merge by videoId):
   {"videoId", "url", "paidPromotion": true|false, "evidence": "what you saw",
    "collectedAt": ISO}
   For paidPromotion true: ROOT\chrome\youtube\screens\<videoId>.png showing the label and
   a discovery row (found_via "artist").

REPORT at the end: per search term, paid videos found; per creator, stories seen / saved
paid / saved suspected / skipped and videos seen / paid / suspected; new creators found
(handle, brand, count); handles you fixed or skipped.
```

## Session C: brand contacts

```
Follow the shared rules above (the ad decision does not apply to you).

YOUR JOB: one or more public business contacts for brands.

BRANDS: every brand in ROOT\chrome\discovery\*.json (read them again when you finish, new
rows may have arrived), plus each of their competitors from
C:\Users\Emanuel Marcu\Documents\Github\deal-os\backend\seed\brands.csv.
Start with the Priority A categories of the targets file.

For each brand, look in this order and stop when you have a good one. An email beats a
contact form, and a contact form beats a phone number:
1) the brand's own Romanian website: contact, marketing, partnerships, "colaborări",
   "sponsorizări" pages;
2) the brand's Instagram business profile: the "Email" button (shown in the Instagram app),
   else its "Contact" button;
3) the brand's agency page, if the brand names its agency;
4) press and media pages: "presă", "media", "newsroom", press releases and their contact
   footer;
5) the agency credited in the brand's posts or in the press (e.g. "campanie realizată de");
6) the parent company's marketing or PR contact, when the brand has none of its own.
A named person only if the company itself publishes the name with that role.
Never use LinkedIn. Never guess an address from a pattern.
Never fill a form or send anything.

Write ROOT\chrome\contacts\brands.json (merge by brand + value):
{"brand": "name as in brands.csv, or as tagged", "handles": ["brand's Instagram/TikTok
 accounts, no @"], "value": "email, phone or contact-form URL",
 "channel": "email|form|phone", "kind": "generic|person|agency",
 "sourceUrl": "the page where you saw it",
 "foundAt": "YYYY-MM-DD"}

REPORT at the end: brands with a contact (with channel and kind), brands with no public
contact.
```

## Backfill: follower counts (run once, about 5 minutes)

```
Follow the shared rules above. Session name: profiles.

For every Instagram handle that has a file in ROOT\apify\instagram\ or
ROOT\chrome\stories\instagram\, open the profile and read the follower count in the
header. Merge into ROOT\chrome\profiles\instagram.json (merge by handle):
{"handle": "no @", "followers": number, "capturedAt": ISO}
Write the exact number ("1.2M" = 1200000, "85.4K" = 85400). Change nothing else.
REPORT: handles written, handles skipped and why.
```

## Session D: Future Stars profile checks (#168)

Session D does not use the AD DECISION and WHAT TO SAVE rules. It uses the other shared rules,
except the login-wall rule: a login wall does not stop this session (see step 3).

```
Follow the shared rules above, except AD DECISION, WHAT TO SAVE and the login-wall rule.

YOUR JOB: profile checks for Future Stars. You only read pages. Code makes the verdict.

FOLDER = ROOT\chrome\prospect_checks\<org id>  (the folder the app reports as the queue path;
         the person running you gives the org id)

1) Read FOLDER\queue.json. It has "prospects": a list of {"prospectId", "platform",
   "handle", "profileUrl", "followersStored"}. Do the prospects in the list order.
2) Before each prospect, look for FOLDER\results\<platform>-<handle in lower case>.json. If
   the file exists, the prospect is done: go to the next one. (A file the app refused is
   moved to FOLDER\rejected, so a prospect with no file in results is yours to check.)
3) Open "profileUrl". Do not log in. Do not follow, like, comment or send a message.
   - If the page says the account does not exist: write the file with found=false and
     null for all other values.
   - If the account is private: write the file with found=true, private=true, the
     follower count if you can see it, and null for the other values.
   - If a login wall blocks part of the page: write found=true with the values you can
     see. Write null for the values you cannot see.
4) Read the follower count in the profile header. Write the exact number
   ("1.2M" = 1200000, "85.4K" = 85400).
5) Read the 12 newest posts (not pinned posts). For each post write:
   {"url", "postedAt": "YYYY-MM-DD" or null, "postedAgo": text or null,
    "views": number or null, "paidLabel": true, false or null}
   Use no other field names. Numbers are numbers and true/false are booleans, not text.
   Read as much as you can from the profile grid. Do not open posts only to read views.
   - TikTok: read the views from the grid. Do not open videos to get the date: write
     "postedAt": null. The backend gets the date from the video link.
   - YouTube: open the Videos tab. Read the views and the date text from the list. Write the
     text exactly as the page shows it in "postedAgo" (for example "2 weeks ago") and write
     "postedAt": null. Do not calculate a date: the backend does it from "checkedAt".
   - Instagram: open the Reels tab and read the plays from the grid as "views". To get
     dates, open the posts from newest to oldest. Stop opening posts when a post is older
     than 30 days. Write "postedAt": null for the posts you did not open.
   - "paidLabel": true if you saw a paid-partnership label on an opened post, false if
     you opened the post and saw no label, null if you did not open the post.
6) Decide "accountKind" from the bio and the posts:
   "person" (one real creator), "brand" (a company or product), "fan_page" (posts about
   another person), "repost_page" (reposts of other people's clips), "unclear" (you
   cannot tell). Write the reason in one sentence in "accountKindReason".
7) Decide "romanian" from the bio, the captions and the spoken language: true, false, or
   null if you cannot tell. Write the reason in one sentence in "romanianReason".
7b) Decide "contentStyle": what a brand would get from this creator. Open the 3 newest
   videos (not pinned). Look at several frames of each, the on-screen text, the subtitles
   and the caption. You cannot hear audio: decide only from what you can see.
   "talks"    : in most of these videos the creator speaks to the camera or over the
                video (a face that speaks to the camera in several frames, subtitles or
                auto-captions of their own speech, or a caption that quotes what they say).
   "performs" : the creator shows a skill on camera: music, dance, art, cooking, sport,
                acted comedy sketches.
   "personal" : selfies, photo slideshows, outfit, trip or day-in-my-life clips with no
                format and no speech.
   "edits"    : montages or clips (of cars, games, other people, scenery) set to music,
                with no voice of their own.
   "unclear"  : you cannot tell, or the videos mix the kinds with no main kind.
   Write the reason in one sentence in "contentStyleReason". Name what you saw.
   For an account that is not found or is private, write null for both.
7c) Decide "adRisks": is this creator safe for a brand to put its name next to? Use the
   same videos, plus the bio and the 12 newest captions. Write a list with each risk you
   saw at least once (empty list [] when you saw none):
   "profanity" : swear words or vulgar language in captions, on-screen text or subtitles
   "sexual"    : nudity, sexual acts or strongly sexual poses or jokes
   "violence"  : fights, weapons, threats, blood
   "drugs"     : illegal drugs, or drug use shown as fun
   "alcohol_tobacco" : drinking, smoking or vaping shown as the point of the post
   "gambling"  : betting, casino, or crypto or "get rich" schemes promoted
   "politics"  : political campaigning, a party or a politician promoted or attacked
   "hate"      : insults or mockery of a group (ethnic, religious, gender, disability)
   "dangerous" : dangerous stunts or challenges that people could copy
   "shock"     : gore, cruelty to animals, or content made only to shock
   Be strict, but count only what you saw. A single beer at a dinner is not a risk.
   Write in "adRisksReason" one sentence that names the post and what you saw, or
   "No risk seen in the 3 videos and 12 captions" for an empty list.
   For an account that is not found or is private, write null for both.
8) Take one screenshot of the profile header (name, follower count, bio). Save it as
   FOLDER\screens\<platform>-<handle in lower case>.png.
9) Write FOLDER\results\<platform>-<handle in lower case>.json:
   {"prospectId": number from the queue, "platform", "handle", "profileUrl",
    "checkedAt": ISO 8601 with offset, from the clock when you read the page, "found": true|false, "private": true|false,
    "followers": number|null, "accountKind": "...", "accountKindReason": "...",
    "romanian": true|false|null, "romanianReason": "...",
    "contentStyle": "talks"|"performs"|"personal"|"edits"|"unclear"|null,
    "contentStyleReason": "..." or null,
    "adRisks": [zero or more of the risk names above] or null,
    "adRisksReason": "..." or null,
    "posts": [up to 12 posts, newest first],
    "screenshot": "<platform>-<handle in lower case>.png" or null}
   Then go to the next prospect.

Never invent a value. If you cannot see it, write null.

REPORT at the end: prospects checked; prospects skipped and why; prospects with a login
wall (and which values are null).
```
