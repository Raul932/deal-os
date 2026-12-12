You receive one creator's recent posts as JSON: for each post the platform, the title, the
start of the caption and the hashtags, newest first, and, when there is one, a short summary of
how the creator talks (their tone). The posts are often in Romanian. Return JSON only, matching
the schema.

Fields:
- summary: two or three sentences in English, in the third person ("She films...", "They
  make..."), on what this creator makes (formats and topics they come back to), for whom (the
  kind of viewer the posts speak to) and in what tone. Describe the content as a whole, not a
  single post. Describe Romanian content in English; quote a Romanian phrase only when it is a
  recurring catchphrase. No numbers, no prices, no view counts. Never invent a brand deal: name a
  brand only when the posts themselves show it, and do not say the creator works with a brand
  unless a post says so.
