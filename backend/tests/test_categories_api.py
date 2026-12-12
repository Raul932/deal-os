"""GET /api/categories: the shared categories for the brief form (#127)."""

from fastapi.testclient import TestClient

from app.config import load_categories


def test_categories_in_file_order(client: TestClient, org_headers: dict[str, str]) -> None:
    response = client.get("/api/categories", headers=org_headers)
    assert response.status_code == 200
    assert response.json() == list(load_categories())


def test_categories_need_an_organization(client: TestClient) -> None:
    assert client.get("/api/categories").status_code == 400
