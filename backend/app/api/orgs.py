"""Organizations. Listing and creating are real (the frontend needs a real ID for
`X-Org-Id`); the setup status is a stub until the organization setup issue (#51)."""

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.api.mocks import mock
from app.models.schemas import Organization, OrganizationCreate, SetupStatus
from app.services.orgs import OrgExistsError, create_org, list_orgs

router = APIRouter(tags=["orgs"])


@router.get("/orgs", response_model=list[Organization])
def list_organizations(conn: Db) -> list[Organization]:
    return list_orgs(conn)


@router.post("/orgs", status_code=201, response_model=Organization)
def create_organization(body: OrganizationCreate, conn: Db) -> Organization:
    try:
        return create_org(conn, body.name)
    except OrgExistsError as error:
        raise HTTPException(409, "An organization with this name already exists") from error


@router.get("/orgs/{org_id}", response_model=SetupStatus)
def get_setup_status(org_id: int, org: CurrentOrg) -> SetupStatus:
    return mock("setup_status", SetupStatus)
