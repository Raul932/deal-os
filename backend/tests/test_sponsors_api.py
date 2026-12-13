import json
import sqlite3
from collections.abc import Mapping

import pytest
from fastapi.testclient import TestClient

from app.models.schemas import Organization, SponsorCreate
from app.services.cache import JsonValue
from app.services.ledger import detect_creator
from app.services.llm import LlmConfigError, LlmError, ModelClient
from app.services.orgs import add_sponsor, find_sponsor, create_org, list_sponsors
from tests.test_briefs_api import FakeClient
from tests.test_ledger import make_creator_with_posts, youtube_post

BRAUN: dict[str, JsonValue] = {
    "category": "beauty",
    "competitors": ["Philips", "Braun", "Remington"],
    "adjacent_categories": ["beauty", "ecommerce", "toys"],
    "cooldown_days": 60,
    "name_variants": ["braun", "Braun Romania"],
}


class ScriptedClient:
    """Answers in turn from `answers` (the last one repeats) and records each user text."""

    def __init__(self, *answers: Mapping[str, JsonValue] | LlmError) -> None:
        self.answers = list(answers)
        self.users: list[str] = []

    @property
    def model_id(self) -> str:
        return "fake"

    def generate(self, system: str, user: str, schema: dict[str, JsonValue]) -> str:
        self.users.append(user)
        answer = self.answers[min(len(self.users), len(self.answers)) - 1]
        if isinstance(answer, LlmError):
            raise answer
        return json.dumps(answer)


def suggest(client: TestClient, headers: dict[str, str], brand: str):  # noqa: ANN201
    return client.post("/api/sponsors/suggest", headers=headers, json={"brand": brand})


def test_suggest_returns_a_cleaned_expansion(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    use_llm.append(ScriptedClient(BRAUN))
    r = suggest(client, org_headers, "Braun")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["category"] == "beauty"
    assert body["competitors"] == ["Philips", "Remington"]
    assert body["adjacent_categories"] == ["ecommerce"]
    assert body["cooldown_days"] == 60
    assert body["name_variants"] == ["Braun", "Braun Romania"]


def test_suggest_retries_an_unlisted_category_then_502s(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    fake = ScriptedClient(BRAUN | {"category": "furniture"})
    use_llm.append(fake)
    r = suggest(client, org_headers, "IKEA")
    assert r.status_code == 502
    assert "failed validation twice" in r.json()["detail"]
    assert len(fake.users) == 2
    assert "failed validation" in fake.users[1]


def test_suggest_blank_brand_is_422_without_llm(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    fake = ScriptedClient(BRAUN)
    use_llm.append(fake)
    r = suggest(client, org_headers, "  ")
    assert r.status_code == 422
    assert r.json()["detail"] == "Type a brand name"
    assert fake.users == []


def test_suggest_llm_errors_map(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    use_llm.append(FakeClient(error=LlmConfigError("GEMINI_API_KEY is not set")))
    r = suggest(client, org_headers, "Braun")
    assert (r.status_code, r.json()["detail"]) == (503, "GEMINI_API_KEY is not set")
    use_llm.append(FakeClient(error=LlmError("Gemini rate limit: try again in a minute")))
    r = suggest(client, org_headers, "Braun")
    assert (r.status_code, r.json()["detail"]) == (502, "Gemini rate limit: try again in a minute")


# --- The catalog -------------------------------------------------------------------------

BRAUN_SPONSOR = {
    "brand": "Braun",
    "category": "beauty",
    "competitors": ["Philips"],
    "is_ecosystem_partner": True,
    "name_variants": ["Braun"],
}


def test_sponsor_crud_stores_the_partner_flag(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    created = client.post("/api/sponsors", headers=org_headers, json=BRAUN_SPONSOR)
    assert created.status_code == 201, created.text
    sponsor = created.json()
    assert sponsor["is_ecosystem_partner"] is True
    assert sponsor["competitors"] == ["Philips"] and sponsor["cooldown_days"] == 60
    assert client.get("/api/sponsors", headers=org_headers).json() == [sponsor]
    path = f"/api/sponsors/{sponsor['id']}"
    patched = client.patch(path, headers=org_headers, json={"cooldown_days": 90})
    assert patched.status_code == 200, patched.text
    assert patched.json() == {**sponsor, "cooldown_days": 90}
    assert client.delete(path, headers=org_headers).status_code == 204
    assert client.get("/api/sponsors", headers=org_headers).json() == []


def test_sponsors_are_listed_by_brand(client: TestClient, org_headers: dict[str, str]) -> None:
    for brand in ("pepsi", "Coca-Cola", "Fanta"):
        body = {"brand": brand, "category": "soft_drinks"}
        assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    brands = [s["brand"] for s in client.get("/api/sponsors", headers=org_headers).json()]
    assert brands == ["Coca-Cola", "Fanta", "pepsi"]


def test_duplicate_brand_is_409(client: TestClient, org_headers: dict[str, str]) -> None:
    for brand in ("Pepsi", "Coca-Cola"):
        body = {"brand": brand, "category": "soft_drinks"}
        assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    dup = {"brand": "pépsi", "category": "soft_drinks"}
    r = client.post("/api/sponsors", headers=org_headers, json=dup)
    assert r.status_code == 409
    assert r.json()["detail"] == "pépsi is already in the catalog"
    cola = client.get("/api/sponsors", headers=org_headers).json()[0]
    r = client.patch(f"/api/sponsors/{cola['id']}", headers=org_headers, json={"brand": "PEPSI"})
    assert r.status_code == 409
    assert r.json()["detail"] == "PEPSI is already in the catalog"
    same = client.patch(
        f"/api/sponsors/{cola['id']}", headers=org_headers, json={"brand": "COCA-COLA"}
    )
    assert same.status_code == 200 and same.json()["brand"] == "COCA-COLA"


def test_unknown_category_is_422(client: TestClient, org_headers: dict[str, str]) -> None:
    r = client.post(
        "/api/sponsors", headers=org_headers, json={**BRAUN_SPONSOR, "category": "furniture"}
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown category: furniture"
    sponsor = client.post("/api/sponsors", headers=org_headers, json=BRAUN_SPONSOR).json()
    r = client.patch(
        f"/api/sponsors/{sponsor['id']}",
        headers=org_headers,
        json={"adjacent_categories": ["toys"]},
    )
    assert r.status_code == 422
    assert r.json()["detail"] == "Unknown category: toys"


def test_patch_missing_sponsor_is_404(client: TestClient, org_headers: dict[str, str]) -> None:
    assert client.patch("/api/sponsors/99", headers=org_headers, json={}).status_code == 404
    assert client.delete("/api/sponsors/99", headers=org_headers).status_code == 404


def test_sponsors_are_org_scoped(
    client: TestClient, conn: sqlite3.Connection, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    theirs, _ = add_sponsor(conn, other.id, SponsorCreate(brand="Pepsi", category="soft_drinks"))
    assert client.get("/api/sponsors", headers=org_headers).json() == []
    path = f"/api/sponsors/{theirs.id}"
    assert client.patch(path, headers=org_headers, json={"cooldown_days": 5}).status_code == 404
    assert client.delete(path, headers=org_headers).status_code == 404
    assert list_sponsors(conn, other.id) == [theirs]


# --- Saving reruns Layer 1 ---------------------------------------------------------------


def _ledger(conn: sqlite3.Connection, org_id: int) -> list[tuple[str, str, str, str]]:
    rows = conn.execute(
        "SELECT e.brand, e.exposure_type, e.evidence_url, e.detector FROM brand_exposures e"
        " JOIN creators c ON c.id = e.creator_id WHERE c.org_id = ? ORDER BY e.id",
        (org_id,),
    )
    return [tuple(r) for r in rows]


def _two_orgs_with_a_post(
    conn: sqlite3.Connection, org: Organization, title: str
) -> tuple[Organization, int]:
    """Org A (`org`) and org B each have a creator with the same post, already run once."""
    other = create_org(conn, "Other Org")
    mine = make_creator_with_posts(conn, org.id, [youtube_post("y1", title)])
    theirs = make_creator_with_posts(conn, other.id, [youtube_post("y1", title)], name="B")
    detect_creator(conn, org.id, mine)
    detect_creator(conn, other.id, theirs)
    assert _ledger(conn, org.id) == []
    return other, mine


URL = "https://www.youtube.com/watch?v=y1"


def test_saving_a_sponsor_puts_old_posts_in_the_ledger(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    other, _ = _two_orgs_with_a_post(conn, org, "Vlog cu Braun #ad")
    body = {"brand": "Braun", "category": "beauty", "name_variants": ["Braun Romania"]}
    assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    assert _ledger(conn, org.id) == [("Braun", "paid_ad", URL, "layer1_text")]
    assert _ledger(conn, other.id) == []


def test_a_variant_alone_is_matched(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    _two_orgs_with_a_post(conn, org, "Vlog cu Braun Romania #ad")
    body = {"brand": "Braun Ro", "category": "beauty", "name_variants": ["Braun Romania"]}
    assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    assert [r[0] for r in _ledger(conn, org.id)] == ["Braun Ro"]


def test_rename_moves_the_rows(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    _two_orgs_with_a_post(conn, org, "Vlog cu Braun #ad")
    body = {"brand": "Braun", "category": "beauty"}
    sponsor = client.post("/api/sponsors", headers=org_headers, json=body).json()
    assert [r[0] for r in _ledger(conn, org.id)] == ["Braun"]
    rename = {"brand": "Braun Romania"}
    r = client.patch(f"/api/sponsors/{sponsor['id']}", headers=org_headers, json=rename)
    assert r.status_code == 200, r.text
    assert _ledger(conn, org.id) == []


def test_delete_prunes_only_layer1(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    _, mine = _two_orgs_with_a_post(conn, org, "Vlog cu Braun #ad")
    body = {"brand": "Braun", "category": "beauty"}
    sponsor = client.post("/api/sponsors", headers=org_headers, json=body).json()
    conn.execute(
        "INSERT INTO brand_exposures (creator_id, content_item_id, brand, category,"
        " exposure_type, evidence_url, posted_at, detector)"
        " SELECT creator_id, content_item_id, brand, category, 'audio_mention', evidence_url,"
        " posted_at, 'layer2_audio' FROM brand_exposures WHERE creator_id = ?",
        (mine,),
    )
    conn.commit()
    assert client.delete(f"/api/sponsors/{sponsor['id']}", headers=org_headers).status_code == 204
    assert _ledger(conn, org.id) == [("Braun", "audio_mention", URL, "layer2_audio")]


def test_brand_is_stripped_and_a_variant_clash_is_409(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    pepsi = {"category": "soft_drinks", "name_variants": ["Pepsi Max"]}
    r = client.post("/api/sponsors", headers=org_headers, json={"brand": " Pepsi ", **pepsi})
    assert r.status_code == 201 and r.json()["brand"] == "Pepsi"
    for brand in ("pepsi max", "PEPSI"):
        r = client.post(
            "/api/sponsors", headers=org_headers, json={"brand": brand, "category": "soft_drinks"}
        )
        assert r.status_code == 409, brand
    r = client.post(
        "/api/sponsors",
        headers=org_headers,
        json={"brand": "Fanta", "category": "soft_drinks", "name_variants": [" pepsi max "]},
    )
    assert r.status_code == 409
    fanta = client.post(
        "/api/sponsors", headers=org_headers, json={"brand": "Fanta", "category": "soft_drinks"}
    ).json()
    path = f"/api/sponsors/{fanta['id']}"
    assert client.patch(path, headers=org_headers, json={"brand": "Pepsi Max"}).status_code == 409
    ok = client.patch(path, headers=org_headers, json={"brand": " Fanta Zero "})
    assert ok.status_code == 200 and ok.json()["brand"] == "Fanta Zero"


def test_suggest_retries_when_only_the_brand_is_a_competitor(
    client: TestClient,
    org_headers: dict[str, str],
    use_llm: list[ModelClient],
) -> None:
    only_itself: dict[str, JsonValue] = {**BRAUN, "competitors": ["Braun"]}
    fake = ScriptedClient(only_itself, BRAUN)
    use_llm.append(fake)
    r = suggest(client, org_headers, "Braun")
    assert r.status_code == 200 and r.json()["competitors"] == ["Philips", "Remington"]
    assert len(fake.users) == 2
    empty: dict[str, JsonValue] = {**BRAUN, "competitors": []}
    use_llm.append(ScriptedClient(empty))
    assert suggest(client, org_headers, "Gillette").status_code == 502


# --- CSV import (#52) --------------------------------------------------------------------

SPONSOR_CSV = (
    "﻿brand,category,competitors,adjacent_categories,cooldown_days,budget_tier,"
    "age_restriction,is_ecosystem_partner,notes\n"
    "Braun,beauty,Philips;Remington,,60,mid,,no,\n"
    "Masa,furniture,,,60,mid,,no,\n"
    "Braun,beauty,Philips;Remington,,90,mid,,no,\n"
)


def _upload(client: TestClient, headers: dict[str, str], content: bytes):  # noqa: ANN202
    files = {"file": ("brands.csv", content, "text/csv")}
    return client.post("/api/sponsors/import", files=files, headers=headers)


def test_import_sponsors_counts_and_reruns_layer1(  # AC 5
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    other, _ = _two_orgs_with_a_post(conn, org, "Vlog cu Braun #ad")
    r = _upload(client, org_headers, SPONSOR_CSV.encode("utf-8"))
    assert r.status_code == 200, r.text
    assert r.json() == {
        "created": 1,
        "updated": 1,
        "skipped": 1,
        "errors": ["row 2: unknown category furniture"],
    }
    [braun] = list_sponsors(conn, org.id)
    assert (braun.brand, braun.cooldown_days) == ("Braun", 90)
    assert _ledger(conn, org.id) == [("Braun", "paid_ad", URL, "layer1_text")]
    assert _ledger(conn, other.id) == []


def test_import_sponsors_other_org_untouched(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    other = create_org(conn, "Other Org")
    add_sponsor(conn, other.id, SponsorCreate(brand="Braun", category="beauty", cooldown_days=30))
    assert _upload(client, org_headers, SPONSOR_CSV.encode("utf-8")).status_code == 200
    [theirs] = list_sponsors(conn, other.id)
    assert theirs.cooldown_days == 30


@pytest.mark.parametrize(
    ("content", "detail"),
    [
        (b"brand,category\n\xff\xfe\x00bad\n", "The file is not UTF-8 CSV"),
        (b"brand\nBraun\n", "missing column: category"),
    ],
)
def test_import_sponsors_bad_file_is_422(
    client: TestClient, org_headers: dict[str, str], content: bytes, detail: str
) -> None:
    r = _upload(client, org_headers, content)
    assert r.status_code == 422
    assert r.json()["detail"] == detail


# --- #182: the list shows roster sponsors -------------------------------------------------


def _brands(client: TestClient, headers: dict[str, str], query: str = "") -> list[str]:
    r = client.get(f"/api/sponsors{query}", headers=headers)
    assert r.status_code == 200, r.text
    return [s["brand"] for s in r.json()]


def test_market_brand_hidden_until_a_roster_paid_post(  # #182 AC 2
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Braun", category="beauty"))  # seeded
    assert _brands(client, org_headers) == []
    assert _brands(client, org_headers, "?include_market=true") == ["Braun"]
    creator = make_creator_with_posts(conn, org.id, [youtube_post("y1", "Vlog cu Braun #ad")])
    detect_creator(conn, org.id, creator)
    [row] = client.get("/api/sponsors", headers=org_headers).json()
    assert (row["brand"], row["is_roster_sponsor"], row["roster_paid_posts"]) == (
        "Braun",
        True,
        1,
    )


def test_posted_sponsor_is_listed_with_no_exposure(  # #182 AC 3
    client: TestClient, org_headers: dict[str, str]
) -> None:
    body = {"brand": "FOREO", "category": "beauty"}
    assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    [row] = client.get("/api/sponsors", headers=org_headers).json()
    assert (row["brand"], row["is_roster_sponsor"], row["roster_paid_posts"]) == (
        "FOREO",
        True,
        0,
    )


def test_csv_import_marks_rows_as_added_by_hand(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    r = _upload(client, org_headers, b"brand,category\nFOREO,beauty\n")
    assert r.status_code == 200, r.text
    assert _brands(client, org_headers) == ["FOREO"]


def test_posting_a_hidden_market_brand_promotes_it(  # #182 I1
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    add_sponsor(conn, org.id, SponsorCreate(brand="Braun", category="beauty"))  # seeded
    assert _brands(client, org_headers) == []
    body = {"brand": "braun", "category": "beauty"}
    r = client.post("/api/sponsors", headers=org_headers, json=body)
    assert r.status_code == 201, r.text
    assert (r.json()["brand"], r.json()["is_roster_sponsor"]) == ("Braun", True)
    assert _brands(client, org_headers) == ["Braun"]
    assert _brands(client, org_headers, "?include_market=true") == ["Braun"]


def test_posting_a_roster_sponsor_is_409(
    client: TestClient, org_headers: dict[str, str]
) -> None:
    body = {"brand": "FOREO", "category": "beauty"}
    assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 409


def test_roster_fields_are_real_on_the_list_and_none_in_find_sponsor(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:  # #182 S2
    body = {"brand": "FOREO", "category": "beauty"}
    assert client.post("/api/sponsors", headers=org_headers, json=body).status_code == 201
    [row] = client.get("/api/sponsors", headers=org_headers).json()
    assert (row["is_roster_sponsor"], row["roster_paid_posts"]) == (True, 0)
    found = find_sponsor(conn, org.id, "FOREO")
    assert found is not None
    assert (found.is_roster_sponsor, found.roster_paid_posts) == (None, None)
