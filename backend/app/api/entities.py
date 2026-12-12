"""Own brands (labels, agencies, production companies, events) of the organization in
`X-Org-Id`."""

from fastapi import APIRouter, HTTPException, Response

from app.api.deps import CurrentOrg, Db
from app.models.schemas import Entity, EntityCreate
from app.services import orgs
from app.services.orgs import EntityInUseError, InvalidEntityNameError, add_entity

router = APIRouter(tags=["entities"])


@router.get("/entities", response_model=list[Entity])
def list_entities(org: CurrentOrg, conn: Db) -> list[Entity]:
    return orgs.list_entities(conn, org.id)


@router.post("/entities", status_code=201, response_model=Entity)
def create_entity(body: EntityCreate, org: CurrentOrg, conn: Db) -> Entity:
    try:
        entity, created = add_entity(conn, org.id, body)
    except InvalidEntityNameError as error:
        raise HTTPException(422, str(error)) from None
    if not created:
        raise HTTPException(409, f"{entity.name} already exists")
    return entity


@router.delete("/entities/{entity_id}", status_code=204)
def delete_entity(entity_id: int, org: CurrentOrg, conn: Db) -> Response:
    try:
        found = orgs.delete_entity(conn, org.id, entity_id)
    except EntityInUseError as error:
        raise HTTPException(
            409,
            f"{error.name} is still used by {error.creators} creators"
            f" and {error.productions} productions",
        ) from None
    if not found:
        raise HTTPException(404, "Entity not found")
    return Response(status_code=204)
