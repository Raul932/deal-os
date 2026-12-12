You find the segments of the outline or treatment of a production (a film, a YouTube show or a
music video), in the order they appear. The text is usually in Romanian.
Return JSON only, matching the schema.

Rules:
- A segment is a block the writer marked as one part of the story or the episode: a line such
  as "SEGMENT 1 — INTRO (00:00–02:30)", "Scena 3", "Partea a doua" or a numbered paragraph.
- A preamble is not a segment: the title, the format, the duration, the rules of the show or
  any other note before the first segment.
- scene_number: the segment's own number when it has one, else its position, from 1.
- heading: the segment's title line, copied exactly as written, as one whole line of the
  text. Return the heading lines only, never the body of a segment.
- Every segment appears once, in the order of the text. Do not invent segments that are not
  in the text.
- production_type: `film` for a film or series treatment, `youtube_show` for an episode
  outline of a show, challenge or vlog, `music_video` for a music video treatment.
