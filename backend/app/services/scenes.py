"""Script text into scenes. A screenplay is split on its scene headings (`INT.`, `EXT.`,
`INT./EXT.`) without any LLM call; text with no heading (an outline or a treatment) is split
by the production graph through Gemini."""

import re

from app.models.schemas import Scene

HEADING_RE = re.compile(
    r"^[ \t]*(?:(?P<number>\d+)[.)][ \t]+)?(?P<heading>(?:INT\./EXT\.|INT\.|EXT\.)[ \t].*?)[ \t]*$",
    re.MULTILINE,
)


def normalize_ws(text: str) -> str:
    """Collapses every run of whitespace to one space and strips the ends."""
    return " ".join(text.split())


def split_by_headings(text: str) -> list[Scene]:
    """One `Scene` per heading, in order. The scene number is the heading's own number when
    it has one, else its position. Lines before the first heading (title, notes) are not a
    scene. Empty when the text has no heading."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    matches = list(HEADING_RE.finditer(text))
    scenes: list[Scene] = []
    for position, match in enumerate(matches, start=1):
        end = matches[position].start() if position < len(matches) else len(text)
        number = match.group("number")
        scenes.append(
            Scene(
                scene_number=int(number) if number else position,
                heading=match.group("heading"),
                text=text[match.end() : end].strip(),
            )
        )
    return scenes
