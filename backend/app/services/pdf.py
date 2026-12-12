"""Brief text from PDF uploads (PyMuPDF), and the whitespace normalisation every brief gets."""

import pymupdf

MAX_PDF_BYTES = 10 * 1024 * 1024
PDF_MAGIC = b"%PDF"


class PdfError(Exception):
    """The file is not a PDF PyMuPDF can open."""


def normalize_text(text: str) -> str:
    """Collapses every run of whitespace to one space, so a pasted brief and the same brief
    from a PDF give the same LLM input."""
    return " ".join(text.split())


def is_pdf(data: bytes) -> bool:
    return data.startswith(PDF_MAGIC)


def pdf_text(data: bytes) -> str:
    """The text layer of every page, in page order. Empty for a scanned PDF."""
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            return "\n".join(str(page.get_text()) for page in doc)  # pyright: ignore[reportUnknownArgumentType, reportUnknownMemberType, reportUnknownVariableType]
    except Exception as error:  # MuPDF raises its own error classes on damaged files
        raise PdfError(str(error)) from None
