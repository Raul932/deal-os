"""Brand contacts: a rep marks a scraped contact verified, bounced or opted out (#114)."""

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentOrg, Db
from app.models.schemas import BrandContact, ContactStatusUpdate
from app.services.brand_contacts import set_status

router = APIRouter(tags=["radar"])


@router.patch("/brand-contacts/{contact_id}", response_model=BrandContact)
def update_contact_status(
    contact_id: int, body: ContactStatusUpdate, org: CurrentOrg, conn: Db
) -> BrandContact:
    contact = set_status(conn, org.id, contact_id, body.status)
    if contact is None:
        raise HTTPException(404, "Contact not found")
    return contact
