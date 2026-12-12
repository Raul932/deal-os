"""A second organization, set up through the API alone, sees nothing of the demo organization,
and the demo organization sees nothing of it (#52, AC 6)."""

import json
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient

from app.api import watchlist as watchlist_api
from app.api.deps import index_deps
from app.main import app
from app.services import cache, ingest, ledger
from app.services.content import IngestedPost, upsert_content_items
from app.services.ledger import detect_creator
from app.services.orgs import create_org, get_org_by_slug, slugify
from scripts.seed_org import DEMO_ORG_NAME, seed_demo_org
from tests.test_briefs_run import run_brief
from tests.test_creators_api import YouTubeFake
from tests.test_indexing import no_cover
from tests.test_ledger import seed_sponsors, tiktok_post, youtube_post
from tests.test_watchlist import DISCOVERY

ORG_B_CREATORS = ("Zara Vlogs", "Tik Maker")
ORG_B_NAMES = (*ORG_B_CREATORS, "Studio Nord", "Panasonic", "Remington", "Philips")


def b_tiktok(*args: object, **kwargs: object) -> list[IngestedPost]:
    return [tiktok_post("b1", "Vlog cu Panasonic #ad"), tiktok_post("b2", "Clip", posted_at=None)]


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv("DEMO_MODE", raising=False)
    cache.reset_stats()
    monkeypatch.setattr(ledger, "evidence_image", no_cover)
    monkeypatch.setattr(ingest, "latest_posts", b_tiktok)
    app.dependency_overrides[index_deps] = YouTubeFake().deps
    yield
    app.dependency_overrides.pop(index_deps, None)


def _seed_demo(conn: sqlite3.Connection, client: TestClient) -> tuple[int, Any]:
    """The demo org from the real seed files; two creators with posts and Layer 1 run; one
    Pepsi brief run to an offer."""
    seed_demo_org(conn)
    demo = get_org_by_slug(conn, slugify(DEMO_ORG_NAME))
    assert demo is not None
    for name, title in (("INNA", "Vlog cu eMAG #ad"), ("Selly", "Vlog cu Glovo #ad")):
        cid = conn.execute(
            "SELECT id FROM creators WHERE org_id = ? AND name = ?", (demo.id, name)
        ).fetchone()["id"]
        upsert_content_items(conn, cid, [youtube_post(f"demo-{cid}", title)])
        detect_creator(conn, demo.id, cid)
    events = run_brief(client, demo.id)
    assert events[-1]["status"] == "done", events[-1]
    offer = client.get(f"/api/offers/{events[-1]['result_id']}", headers=_h(demo.id))
    assert offer.status_code == 200
    return demo.id, offer.json()


def _h(org_id: int) -> dict[str, str]:
    return {"X-Org-Id": str(org_id)}


def _ok(response: httpx2.Response, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def _creator_ids(value: Any) -> set[int]:
    """Every `creator_id` anywhere in a response."""
    found: set[int] = set()
    if isinstance(value, dict):
        for key, item in value.items():  # pyright: ignore[reportUnknownVariableType]
            if key == "creator_id" and isinstance(item, int):
                found.add(item)
            found |= _creator_ids(item)
    elif isinstance(value, list):
        for item in value:  # pyright: ignore[reportUnknownVariableType]
            found |= _creator_ids(item)
    return found


def _named(responses: list[Any], names: set[str]) -> set[str]:
    """The names that appear as whole words in any of the responses."""
    text = "\n".join(json.dumps(r, ensure_ascii=False) for r in responses)
    return {n for n in names if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text)}


def test_second_org_sees_nothing_of_the_demo_org(
    client: TestClient, conn: sqlite3.Connection
) -> None:
    demo_id, demo_offer = _seed_demo(conn, client)
    demo_creators = {
        r["id"]: r["name"]
        for r in conn.execute("SELECT id, name FROM creators WHERE org_id = ?", (demo_id,))
    }
    demo_names = set(demo_creators.values()) | {
        r[0] for r in conn.execute("SELECT name FROM entities WHERE org_id = ?", (demo_id,))
    }
    demo_names |= {
        r[0] for r in conn.execute("SELECT brand FROM sponsor_catalog WHERE org_id = ?", (demo_id,))
    }

    # Org B, through the API only.
    seen: list[Any] = []
    org_b = _ok(client.post("/api/orgs", json={"name": "Second Org"}), 201)
    hb = _h(org_b["id"])
    seen.append(org_b)
    entity = _ok(
        client.post("/api/entities", json={"name": "Studio Nord", "kind": "label"}, headers=hb),
        201,
    )
    seen.append(entity)
    for name, handles in zip(
        ORG_B_CREATORS,
        ({"youtube_handle": "@zara", "tiktok_handle": "@zara"}, {"tiktok_handle": "@tikmaker"}),
        strict=True,
    ):
        body = {"name": name, "entity_id": entity["id"], **handles}
        seen.append(_ok(client.post("/api/creators", json=body, headers=hb), 201))
    sponsors = (
        {
            "brand": "Panasonic",
            "category": "beauty",
            "competitors": ["Remington", "Philips"],
            "name_variants": ["Panasonic"],
        },
        {"brand": "Remington", "category": "beauty", "competitors": ["Panasonic"]},
    )
    for body in sponsors:
        seen.append(_ok(client.post("/api/sponsors", json=body, headers=hb), 201))
    events = run_brief(client, org_b["id"], brand="Panasonic", category="beauty")
    assert events[-1]["status"] == "done", events[-1]
    seen.append(events)

    creators = _ok(client.get("/api/creators", headers=hb))
    assert sorted(c["name"] for c in creators) == sorted(ORG_B_CREATORS)
    assert {c["index_status"] for c in creators} == {"ready"}
    seen.append(creators)
    seen.append(_ok(client.get(f"/api/orgs/{org_b['id']}", headers=hb)))
    seen.append(_ok(client.get("/api/entities", headers=hb)))
    profiles = [_ok(client.get(f"/api/creators/{c['id']}", headers=hb)) for c in creators]
    seen.extend(profiles)
    seen.append(_ok(client.get("/api/sponsors", headers=hb)))
    offer = _ok(client.get(f"/api/offers/{events[-1]['result_id']}", headers=hb))
    assert offer["brand"] == "Panasonic"
    seen.append(offer)

    assert _named(seen, demo_names) == set()
    assert _named(seen, set(ORG_B_NAMES)) == set(ORG_B_NAMES)  # the check can see names
    b_ids = {c["id"] for c in creators}
    assert _creator_ids(seen) == b_ids  # ... and ids
    assert not b_ids & set(demo_creators)
    assert "Panasonic" in {e["brand"] for p in profiles for e in p["exposures"]}

    # The reverse: the demo org sees nothing of org B.
    hd = _h(demo_id)
    demo_seen: list[Any] = [demo_offer]
    for path in (f"/api/orgs/{demo_id}", "/api/entities", "/api/creators", "/api/sponsors"):
        demo_seen.append(_ok(client.get(path, headers=hd)))
    assert _named(demo_seen, set(ORG_B_NAMES)) == set()
    assert {"INNA", "Selly", "Pepsi", "Global Records"} <= _named(demo_seen, demo_names)
    assert {c["id"] for c in demo_seen[3]} == set(demo_creators)
    assert not _creator_ids(demo_seen) & b_ids
    for c in creators:
        assert client.get(f"/api/creators/{c['id']}", headers=hd).status_code == 404
    assert client.get(f"/api/offers/{offer['id']}", headers=hd).status_code == 404
    assert client.get(f"/api/offers/{demo_offer['id']}", headers=hb).status_code == 404


def test_watchlist_is_org_scoped(
    client: TestClient,
    conn: sqlite3.Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # #92, AC 6
    a = create_org(conn, "Org A")
    b = create_org(conn, "Org B")
    seed_sponsors(conn, a.id)  # only A's catalog has eMAG and Glovo
    target = tmp_path / "imports" / "chrome" / "discovery"
    target.mkdir(parents=True)
    (target / "emag.json").write_bytes((DISCOVERY / "emag.json").read_bytes())
    monkeypatch.setattr(watchlist_api, "index_creators", lambda *args: None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    head_a, head_b = {"X-Org-Id": str(a.id)}, {"X-Org-Id": str(b.id)}

    found_a = client.post("/api/watchlist/discover", headers=head_a).json()
    client.post("/api/watchlist/discover", headers=head_b)
    listed_b = client.get("/api/watchlist/candidates", headers=head_b).json()
    ids_a = {c["id"] for c in found_a["candidates"]}
    assert ids_a and ids_a.isdisjoint({c["id"] for c in listed_b})
    assert {
        c["id"] for c in client.get("/api/watchlist/candidates", headers=head_a).json()
    } == ids_a
    some_a = found_a["candidates"][0]["id"]
    for action in ("watch", "dismiss"):
        response = client.post(f"/api/watchlist/candidates/{some_a}/{action}", headers=head_b)
        assert response.status_code == 404
    promoted = [c["creator_id"] for c in found_a["candidates"] if c["creator_id"]]
    assert promoted
    owners = {
        r["org_id"]
        for r in conn.execute(
            f"SELECT org_id FROM creators WHERE id IN ({','.join('?' * len(promoted))})",
            promoted,
        )
    }
    assert owners == {a.id}
