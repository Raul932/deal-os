"""Organizations: list, create, and the setup status of the one in `X-Org-Id`."""

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.models.schemas import Organization, OrganizationCreate, SetupStatus
from app.services.orgs import (
    InvalidOrgNameError,
    OrgExistsError,
    create_org,
    list_orgs,
    setup_status,
)

router = APIRouter(tags=["orgs"])


@router.get("/orgs", response_model=list[Organization])
def list_organizations(conn: Db) -> list[Organization]:
    return list_orgs(conn)


@router.post("/orgs", status_code=201, response_model=Organization)
def create_organization(body: OrganizationCreate, conn: Db) -> Organization:
    try:
        return create_org(conn, body.name)
    except InvalidOrgNameError as error:
        raise HTTPException(422, "The name needs a letter or digit (a-z, 0-9)") from error
    except OrgExistsError as error:
        raise HTTPException(409, "An organization with this name already exists") from error


@router.get("/orgs/{org_id}", response_model=SetupStatus)
def get_setup_status(org_id: int, org: CurrentOrg, conn: Db) -> SetupStatus:
    if org_id != org.id:
        raise HTTPException(404, "Organization not found")
    return setup_status(conn, org.id)
