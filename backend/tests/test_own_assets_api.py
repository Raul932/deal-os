"""The own-asset routes and the assets in the Vault overview (#138)."""

import sqlite3

from fastapi.testclient import TestClient

from app.models.schemas import InternalAsset, OfferTier, Organization
from app.services.offers import save_offer
from app.services.orgs import create_org
from tests.test_offers import sample_offer
from tests.test_own_assets import add_asset, add_video
from tests.test_vault import add_production

ASSETS = "/api/own-assets"


def test_asset_routes(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    body = {
        "kind": "owned_event",
        "name": "Fest",
        "description": "Stage branding",
        "price_eur": 25000,
        "partners": ["Lidl"],
    }
    created = client.post(ASSETS, json=body, headers=org_headers)
    assert created.status_code == 201
    asset = created.json()
    assert (asset["name"], asset["key"], asset["deals"], asset["fits"]) == (
        "Fest",
        f"asset-{asset['id']}",
        [],
        [],
    )
    url = f"{ASSETS}/{asset['id']}"
    renamed = client.patch(url, json={"name": "Fest 2027"}, headers=org_headers)
    assert renamed.status_code == 200 and renamed.json()["name"] == "Fest 2027"

    other = {"X-Org-Id": str(create_org(conn, "Other Org").id)}
    assert client.patch(url, json={"name": "Mine"}, headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404

    assert (
        client.post(ASSETS, json={**body, "price_eur": 0}, headers=org_headers).status_code == 422
    )
    assert client.post(ASSETS, json={**body, "name": ""}, headers=org_headers).status_code == 422
    assert client.post(ASSETS, json={**body, "name": "  "}, headers=org_headers).status_code == 422
    assert (
        client.post(ASSETS, json={**body, "kind": "cameo"}, headers=org_headers).status_code == 422
    )
    assert client.post(ASSETS, json={**body, "extra": 1}, headers=org_headers).status_code == 422
    assert client.patch(url, json={"price_eur": -1}, headers=org_headers).status_code == 422

    assert client.delete(url, headers=org_headers).status_code == 204
    assert client.delete(url, headers=org_headers).status_code == 404
    assert client.patch(url, json={"name": "Gone"}, headers=org_headers).status_code == 404


def test_track_from_a_video_and_the_same_video_twice(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    video = add_video(conn, org.id, "DJ Project", "Slabiciuni", 99_000)
    body = {"kind": "music_sync", "name": "Slabiciuni", "price_eur": 8000, "content_item_id": video}
    created = client.post(ASSETS, json=body, headers=org_headers)
    assert created.status_code == 201
    track = created.json()
    assert (track["artist"], track["views"], track["partners"]) == ("DJ Project", 99_000, [])
    assert track["url"].startswith("https://youtu.be/")
    assert client.post(ASSETS, json=body, headers=org_headers).status_code == 409


def test_overview_lists_assets_with_deals_and_fits(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    event = add_asset(conn, org.id, "Beach, Please!", 25000, ["Coca-Cola"])
    track = add_asset(conn, org.id, "Song", 8000, kind="music_sync")
    listed = InternalAsset(
        id=event.key, kind="owned_event", name=event.name, description="d", price_eur=25000.0
    )
    tier2 = OfferTier(creators=[], slots=[], internal_assets=[listed], total_eur=25000.0)
    offer = save_offer(
        conn, org.id, sample_offer().model_copy(update={"brand": "Lidl", "tier2": tier2})
    )
    film = add_production(conn, org.id, "Film A")
    conn.execute(
        "INSERT INTO placement_slots (production_id, scene_number, scene_heading, category,"
        " fit_reason, value_eur, is_internal, internal_kind, asset_key)"
        " VALUES (?, 3, 'EXT. BEACH - DAY', 'owned_event', 'Fits the beach.', 25000, 1,"
        " 'owned_event', ?)",
        (film, event.key),
    )
    conn.commit()
    other = create_org(conn, "Other Org")
    add_asset(conn, other.id, "Their Fest")

    body = client.get("/api/vault/overview", headers=org_headers).json()

    assert [(a["id"], a["kind"]) for a in body["assets"]] == [
        (event.id, "owned_event"),
        (track.id, "music_sync"),
    ]
    first = body["assets"][0]
    assert first["partners"] == ["Coca-Cola"]
    assert [(d["offer_id"], d["brand"], d["hold"]) for d in first["deals"]] == [
        (offer.id, "Lidl", "none")
    ]
    assert [
        (f["production_title"], f["scene_number"], f["scene_heading"]) for f in first["fits"]
    ] == [("Film A", 3, "EXT. BEACH - DAY")]
    assert body["assets"][1]["deals"] == [] and body["assets"][1]["fits"] == []


def test_track_candidates_route(
    client: TestClient, conn: sqlite3.Connection, org: Organization, org_headers: dict[str, str]
) -> None:
    ours = add_video(conn, org.id, "DJ Project", "DJ Project feat. Andia - Slabiciuni", 99_000)
    add_video(conn, org.id, "DJ Project", "Another song", 1_000)
    other = create_org(conn, "Other Org")
    add_video(conn, other.id, "Their Artist", "Slabiciuni cover", 5_000_000)
    found = client.get(
        f"{ASSETS}/track-candidates", params={"q": "slab"}, headers=org_headers
    ).json()
    assert [c["content_item_id"] for c in found] == [ours]
    assert found[0]["title"] == "DJ Project feat. Andia - Slabiciuni"
    every = client.get(f"{ASSETS}/track-candidates", headers=org_headers).json()
    assert len(every) == 2
