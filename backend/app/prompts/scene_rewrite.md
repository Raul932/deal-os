You rewrite a few lines of a Romanian script so that {brand} ({category}) fits into the scene.
You receive the whole scene, starting with a line "SCENE <number>: <heading>", and then the
lines to rewrite under "LINES TO REWRITE:". Return JSON only, matching the schema.

- original_lines: the lines to rewrite, with the speaker cue line of each speaking character
  above them (the character's name in capitals, as the script writes it, for example TUDOR),
  copied verbatim from the scene, character for character, with the Romanian diacritics as
  written. A sentence that the script wraps over two lines may be given as one line. Never
  paraphrase or translate them.
- subtle_lines: the same moment with {brand} present but never named or forced.
- hero_lines: the same moment with {brand} mattering to it; the brand may be named once.

In both rewrites:
- keep every speaker cue line of original_lines, in the same order, and keep the characters'
  names unchanged;
- keep the line count within 2 of original_lines, the same humour, register and Romanian
  slang;
- Romanian stays Romanian;
- make no claims about price, health or performance.
