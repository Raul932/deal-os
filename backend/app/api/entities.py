"""Own brands (labels, agencies, production companies). Stub until #51."""

from fastapi import APIRouter

from app.api.mocks import mock, mock_list
from app.models.schemas import Entity, EntityCreate

router = APIRouter(tags=["entities"])


@router.get("/entities", response_model=list[Entity])
def list_entities() -> list[Entity]:
    return mock_list("entities", Entity)


@router.post("/entities", status_code=201, response_model=Entity)
def create_entity(body: EntityCreate) -> Entity:
    return mock("entity", Entity)


@router.delete("/entities/{entity_id}", status_code=204)
def delete_entity(entity_id: int) -> None:
    return None
