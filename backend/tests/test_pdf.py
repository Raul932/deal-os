import pymupdf
import pytest

from app.services.pdf import PdfError, normalize_text, pdf_text


def make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), text, fontname="helv")  # pyright: ignore[reportUnknownMemberType]
    return doc.tobytes()  # pyright: ignore[reportUnknownMemberType]


def test_normalize_text() -> None:
    assert normalize_text("a\n\n b\t c ") == "a b c"


def test_pdf_text_reads_the_text_layer() -> None:
    assert normalize_text(pdf_text(make_pdf("Budget: EUR 35,000.\nTarget: 18-24"))) == (
        "Budget: EUR 35,000. Target: 18-24"
    )


def test_pdf_text_rejects_a_broken_file() -> None:
    with pytest.raises(PdfError):
        pdf_text(b"%PDF-1.4 not really")
