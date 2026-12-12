You receive a brand brief and a list of creators, each with a short summary of how the creator
talks (their tone). Rate how well each creator's tone fits the brief: could this creator carry
the brand's objectives and mandatory messages in their own voice, without sounding forced, and
without clashing with the exclusions? Return JSON only, matching the schema.

Fields:
- fits: one entry per creator in the list, with the creator_id exactly as given and tone_fit,
  a number from 0 (the tone clashes with the brief) to 1 (a natural fit). Judge tone only:
  not audience size, prices or past sponsors.
