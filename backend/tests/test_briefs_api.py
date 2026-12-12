import html
import sqlite3
from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from app.config import MOCKS_DIR
from app.models.schemas import Organization, SponsorCreate
from app.services.cache import CacheMissError, JsonValue
from app.services.llm import LlmConfigError, LlmError, ModelClient
from app.services.orgs import add_sponsor
from app.services.pdf import MAX_PDF_BYTES, normalize_text

FIXTURE = (MOCKS_DIR / "parsed_brief.json").read_text(encoding="utf-8")
TEXT = {"text": "Buget: 40.000 EUR. Public: 16–24, România."}


class FakeClient:
    def __init__(self, answer: str = FIXTURE, error: LlmError | None = None) -> None:
        self.answer = answer
        self.error = error

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        if self.error is not None:
            raise self.error
        return self.answer


def test_parse_returns_the_parsed_brief(
    client: TestClient,
    conn: sqlite3.Connection,
    org: Organization,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    use_llm.append(FakeClient())
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["brand"] == "Pepsi"
    assert body["category"] == "soft_drinks"
    assert body["budget_eur"] == 40000
    assert body["target_countries"] == ["RO"]


def test_parse_llm_error_is_502(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient(error=LlmError("Gemini rate limit: try again in a minute")))
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 502
    assert r.json()["detail"] == "Gemini rate limit: try again in a minute"


def test_parse_missing_key_is_503(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient(error=LlmConfigError("GEMINI_API_KEY is not set")))
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 503
    assert r.json()["detail"] == "GEMINI_API_KEY is not set"


def test_parse_is_org_scoped_catalog(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 200
    assert r.json()["category"] is None


def test_parse_demo_mode_cache_miss_is_503(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    class Missing(FakeClient):
        def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
            raise CacheMissError("llm: not cached and DEMO_MODE is on")

    use_llm.append(Missing())
    r = client.post("/api/briefs/parse", headers=org_headers, data=TEXT)
    assert r.status_code == 503
    assert "demo mode" in r.json()["detail"]


BRIEF5 = (Path(__file__).parents[1] / "scripts" / "briefs" / "brief5_revolut.txt").read_text(
    encoding="utf-8"
)


class RecordingClient(FakeClient):
    def __init__(self) -> None:
        super().__init__()
        self.users: list[str] = []
        self.schemas: list[dict[str, JsonValue]] = []

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.schemas.append(schema)
        self.users.append(user)
        return super().generate(system, user, schema)


def make_pdf(text: str) -> bytes:
    """A one-page PDF with `text` in a Unicode font (the base-14 fonts drop the brief's dashes)."""
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_htmlbox(pymupdf.Rect(40, 40, 570, 800), f"<pre>{html.escape(text)}</pre>")  # pyright: ignore[reportUnknownMemberType]
    return doc.tobytes()  # pyright: ignore[reportUnknownMemberType]


def blank_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    return doc.tobytes()  # pyright: ignore[reportUnknownMemberType]


def pdf_file(data: bytes, name: str = "brief.pdf") -> dict[str, tuple[str, bytes, str]]:
    return {"file": (name, data, "application/pdf")}


def test_parse_pdf_equals_pasted_text(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    fake = RecordingClient()
    use_llm.append(fake)
    from_pdf = client.post(
        "/api/briefs/parse", headers=org_headers, files=pdf_file(make_pdf(BRIEF5))
    )
    from_text = client.post("/api/briefs/parse", headers=org_headers, data={"text": BRIEF5})
    assert from_pdf.status_code == 200, from_pdf.text
    assert from_text.status_code == 200, from_text.text
    assert from_pdf.json() == from_text.json()
    # The PDF's text is whitespace-normalised; pasted text goes to the model as typed, so
    # a brief cached before PDF upload existed still hits the cache.
    assert fake.users == [normalize_text(BRIEF5), BRIEF5]


def test_parse_text_and_pdf_concatenates(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    fake = RecordingClient()
    use_llm.append(fake)
    r = client.post(
        "/api/briefs/parse",
        headers=org_headers,
        data={"text": "Note:\n  urgent"},
        files=pdf_file(make_pdf(BRIEF5)),
    )
    assert r.status_code == 200, r.text
    assert fake.users == [normalize_text("Note:\n  urgent" + " " + BRIEF5)]


def test_parse_non_pdf_is_415(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    files = {"file": ("brief.txt", BRIEF5.encode(), "text/plain")}
    r = client.post("/api/briefs/parse", headers=org_headers, files=files)
    assert r.status_code == 415
    assert r.json()["detail"] == "Upload a PDF"


def test_parse_pdf_too_large_is_413(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    data = make_pdf(BRIEF5) + b" " * MAX_PDF_BYTES
    r = client.post("/api/briefs/parse", headers=org_headers, files=pdf_file(data))
    assert r.status_code == 413
    assert r.json()["detail"] == "The PDF is over 10 MB"


def test_parse_pdf_without_text_is_422(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    r = client.post("/api/briefs/parse", headers=org_headers, files=pdf_file(blank_pdf()))
    assert r.status_code == 422
    assert r.json()["detail"] == "The PDF has no text layer (is it scanned?)"


def test_parse_empty_file_part_with_text_is_ignored(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    fake = RecordingClient()
    use_llm.append(fake)
    r = client.post(
        "/api/briefs/parse",
        headers=org_headers,
        data={"text": BRIEF5},
        files={"file": ("", b"", "application/octet-stream")},
    )
    assert r.status_code == 200, r.text
    assert fake.users == [BRIEF5]


def test_parse_empty_file_part_alone_is_400(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    r = client.post(
        "/api/briefs/parse", headers=org_headers, files={"file": ("", b"", "application/pdf")}
    )
    assert r.status_code == 400


def test_parse_truncated_pdf_is_not_a_500(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    use_llm.append(FakeClient())
    data = make_pdf(BRIEF5)
    r = client.post(
        "/api/briefs/parse", headers=org_headers, files=pdf_file(data[: len(data) // 2])
    )
    assert r.status_code in (415, 422), r.text


def test_parse_keeps_the_models_request_and_reads_the_under18_limit(
    client: TestClient, org_headers: dict[str, str], use_llm: list[ModelClient]
) -> None:
    fake = RecordingClient()
    use_llm.append(fake)
    text = "Target: adults. Audience under 18 must be below 10%."
    r = client.post("/api/briefs/parse", headers=org_headers, data={"text": text})
    assert r.status_code == 200, r.text
    assert r.json()["max_under18_share"] == 0.1
    # The model's schema is unchanged from before #17, so cached briefs keep their key.
    assert "max_under18_share" not in fake.schemas[0]["properties"]  # type: ignore[operator]
    assert fake.users == [text]
