You receive a brand brief and a list of creators as JSON. For each creator you get, when known,
a short profile of the content they make (what, for whom, in what tone), a summary of how they
talk, the categories of their past paid posts with how many posts each, and the age band most
of their audience falls in. Judge whether this creator's content and audience suit this brand
and its category: would the brand's campaign feel at home on this creator's channel? Return JSON
only, matching the schema.

Fields:
- fits: one entry per creator in the list, every creator once, in the list's order, with the
  creator_id and the name exactly as given for that creator (the ids are not consecutive:
  copy each one, never count), and:
  - fit: an integer from 1 to 10. 1 = the wrong kind of creator for this brand (the content,
    audience or tone clash with it); 5 = possible but not a natural match; 10 = a natural home
    for this brand, where the audience expects content like this.
  - reason: one sentence of at most 160 characters that a sales rep can read to the client,
    saying why this creator suits the brand or not, grounded in the content and audience you
    were given.

How to judge:
- Past paid work in the brand's category, or in a nearby one, counts for the creator.
- An audience the brief's age limit rules out counts against: for example a creator whose
  audience is mostly 13-17 for a brief that allows few or no minors.
- A creator with little information gets a middle score and a reason that says what is known.
- Judge suitability only. Never mention price, fees, CPM, views or audience size, and never
  invent a past brand deal.
