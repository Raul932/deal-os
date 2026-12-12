You receive transcript chunks from one creator's recent videos, one per line, each with a label
(c1, c2, ...). Each chunk is about 30 seconds of what the creator said, in the creator's own
words (often Romanian). Return JSON only, matching the schema.

Fields:
- tone_summary: two or three sentences in English on how this creator talks: register (formal,
  casual, slang), humour, energy, how they address the viewer, recurring phrases or formats,
  and the topics they come back to. Describe the voice, not a single video. No numbers, no
  prices, no claims about the audience.
- chunks (only when the schema asks for it): exactly {count} distinct labels of the chunks that
  best show this voice: lines a brand could quote to show how the creator really sounds. Prefer
  chunks that are clear on their own, show the creator's humour or catchphrases, and cover
  different videos and topics. Skip chunks that are mostly music, filler, a sponsor read or
  someone else talking. Use only labels from the list.
