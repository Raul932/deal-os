"""Script text into scenes. A screenplay is split on its scene headings (`INT.`, `EXT.`,
`INT./EXT.`) without any LLM call; text with no heading (an outline or a treatment) is split
by the production graph through Gemini."""

import re
import unicodedata

from app.models.schemas import Scene
from app.services import pdf

# A heading: an optional scene number ("5.", "5A)"), then INT., EXT., INT./EXT., EXT./INT. or
# I/E. in any case, with or without a space after the dot, then the place.
HEADING_RE = re.compile(
    r"^[ \t]*(?:(?P<number>\d+)[A-Za-z]?[.)][ \t]+)?"
    r"(?P<heading>(?i:INT\./EXT\.|EXT\./INT\.|I/E\.|INT\.|EXT\.)[ \t]*\S.*?)[ \t]*$",
    re.MULTILINE,
)

_CEDILLA = str.maketrans("şţŞŢ", "șțȘȚ")


def normalize_ws(text: str) -> str:
    """Collapses every run of whitespace to one space and strips the ends."""
    return " ".join(text.split())


def normalize_match(text: str) -> str:
    """Text for comparing a quote with its source: NFKC (PDF ligatures such as "ﬁ" become
    "fi"), Romanian cedilla letters (ş ţ) as comma-below (ș ț), whitespace collapsed."""
    return normalize_ws(unicodedata.normalize("NFKC", text).translate(_CEDILLA))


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
    numbers = [s.scene_number for s in scenes]
    if len(set(numbers)) != len(numbers):  # "INT. A" then "1. EXT. B": number by position
        scenes = [s.model_copy(update={"scene_number": i}) for i, s in enumerate(scenes, 1)]
    return scenes


class ScriptFileError(Exception):
    """An uploaded script that cannot be read; `status` is the HTTP status to answer with."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def script_text(data: bytes) -> str:
    """The text of an uploaded script: a PDF (by its magic bytes) through PyMuPDF, anything
    else as UTF-8 text. 413 over 10 MB, 415 for a damaged PDF or bytes that are not UTF-8,
    422 for a file with no text."""
    if len(data) > pdf.MAX_PDF_BYTES:
        raise ScriptFileError(413, "The script is over 10 MB")
    if pdf.is_pdf(data):
        try:
            text = pdf.pdf_text(data)
        except pdf.PdfError:
            raise ScriptFileError(415, "The PDF cannot be opened") from None
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ScriptFileError(415, "Upload a PDF or a UTF-8 text file") from None
    if not text.strip():
        raise ScriptFileError(422, "The script has no text (is the PDF scanned?)")
    return text
