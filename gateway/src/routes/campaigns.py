"""Campaign management endpoints"""
import logging
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models.database import get_session
from shared.models.tables import Campaign, Contact
from shared.models.enums import CampaignStatus

logger = logging.getLogger(__name__)

router = APIRouter()


# Request/Response Models
class CampaignCreate(BaseModel):
    """Create campaign request"""
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = None
    tenant_id: UUID
    flow_name: str = "motor_renewal"
    language: str = "en-IN"
    max_attempts: int = Field(default=3, ge=1, le=10)
    retry_delay_minutes: int = Field(default=60, ge=5)
    call_window_start: str = Field(default="09:00")
    call_window_end: str = Field(default="18:00")
    telephony_provider: str = "exotel"
    config: dict = Field(default_factory=dict)


class CampaignUpdate(BaseModel):
    """Update campaign request"""
    name: Optional[str] = None
    description: Optional[str] = None
    status: Optional[CampaignStatus] = None
    max_attempts: Optional[int] = None
    retry_delay_minutes: Optional[int] = None
    call_window_start: Optional[str] = None
    call_window_end: Optional[str] = None
    config: Optional[dict] = None


class CampaignResponse(BaseModel):
    """Campaign response"""
    id: UUID
    name: str
    description: Optional[str]
    tenant_id: UUID
    status: CampaignStatus
    flow_name: str
    language: str
    max_attempts: int
    retry_delay_minutes: int
    call_window_start: str
    call_window_end: str
    telephony_provider: str
    total_contacts: int
    completed_contacts: int
    created_at: datetime
    updated_at: Optional[datetime]

    class Config:
        from_attributes = True


class CampaignStats(BaseModel):
    """Campaign statistics"""
    total_contacts: int
    pending: int
    in_progress: int
    completed: int
    failed: int
    interested: int
    callback_scheduled: int
    declined: int
    escalated: int


class ContactCreate(BaseModel):
    """Create contact request"""
    phone_number: str
    name: Optional[str] = None
    email: Optional[str] = None
    policy_number: Optional[str] = None
    metadata: dict = Field(default_factory=dict)


class ContactResponse(BaseModel):
    """Contact response"""
    id: UUID
    campaign_id: UUID
    phone_number: str
    name: Optional[str]
    status: str
    attempts: int
    last_attempt_at: Optional[datetime]
    next_attempt_at: Optional[datetime]
    created_at: datetime

    class Config:
        from_attributes = True


class PaginatedResponse(BaseModel):
    """Paginated response wrapper"""
    items: List
    total: int
    page: int
    page_size: int
    total_pages: int


# Campaign Endpoints
@router.post("", response_model=CampaignResponse, status_code=201)
async def create_campaign(
    campaign: CampaignCreate,
    session: AsyncSession = Depends(get_session),
):
    """
    Create a new campaign.

    A campaign defines the parameters for a batch of outbound calls.
    """
    db_campaign = Campaign(
        name=campaign.name,
        description=campaign.description,
        tenant_id=campaign.tenant_id,
        flow_name=campaign.flow_name,
        language=campaign.language,
        max_attempts=campaign.max_attempts,
        retry_delay_minutes=campaign.retry_delay_minutes,
        call_window_start=campaign.call_window_start,
        call_window_end=campaign.call_window_end,
        telephony_provider=campaign.telephony_provider,
        config=campaign.config,
        status=CampaignStatus.DRAFT,
    )

    session.add(db_campaign)
    await session.commit()
    await session.refresh(db_campaign)

    logger.info(f"Created campaign: {db_campaign.id}")

    return CampaignResponse(
        **db_campaign.__dict__,
        total_contacts=0,
        completed_contacts=0,
    )


@router.get("", response_model=PaginatedResponse)
async def list_campaigns(
    tenant_id: UUID,
    status: Optional[CampaignStatus] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """
    List campaigns for a tenant.

    Supports filtering by status and pagination.
    """
    query = select(Campaign).where(Campaign.tenant_id == tenant_id)

    if status:
        query = query.where(Campaign.status == status)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await session.scalar(count_query)

    # Paginate
    query = query.offset((page - 1) * page_size).limit(page_size)
    query = query.order_by(Campaign.created_at.desc())

    result = await session.execute(query)
    campaigns = result.scalars().all()

    # Get contact counts for each campaign
    items = []
    for campaign in campaigns:
        contact_count = await session.scalar(
            select(func.count()).where(Contact.campaign_id == campaign.id)
        )
        completed_count = await session.scalar(
            select(func.count()).where(
                Contact.campaign_id == campaign.id,
                Contact.status.in_(["completed", "interested", "declined", "callback_scheduled"])
            )
        )
        items.append(CampaignResponse(
            **campaign.__dict__,
            total_contacts=contact_count or 0,
            completed_contacts=completed_count or 0,
        ))

    return PaginatedResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


@router.get("/{campaign_id}", response_model=CampaignResponse)
async def get_campaign(
    campaign_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get campaign details"""
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    contact_count = await session.scalar(
        select(func.count()).where(Contact.campaign_id == campaign_id)
    )
    completed_count = await session.scalar(
        select(func.count()).where(
            Contact.campaign_id == campaign_id,
            Contact.status.in_(["completed", "interested", "declined", "callback_scheduled"])
        )
    )

    return CampaignResponse(
        **campaign.__dict__,
        total_contacts=contact_count or 0,
        completed_contacts=completed_count or 0,
    )


@router.patch("/{campaign_id}", response_model=CampaignResponse)
async def update_campaign(
    campaign_id: UUID,
    update: CampaignUpdate,
    session: AsyncSession = Depends(get_session),
):
    """Update campaign settings"""
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    # Validate status transitions
    if update.status:
        valid_transitions = {
            CampaignStatus.DRAFT: [CampaignStatus.ACTIVE],
            CampaignStatus.ACTIVE: [CampaignStatus.PAUSED, CampaignStatus.COMPLETED],
            CampaignStatus.PAUSED: [CampaignStatus.ACTIVE, CampaignStatus.COMPLETED],
            CampaignStatus.COMPLETED: [],
        }
        if update.status not in valid_transitions.get(campaign.status, []):
            raise HTTPException(
                status_code=400,
                detail=f"Cannot transition from {campaign.status} to {update.status}"
            )

    # Apply updates
    update_data = update.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(campaign, field, value)

    campaign.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(campaign)

    contact_count = await session.scalar(
        select(func.count()).where(Contact.campaign_id == campaign_id)
    )
    completed_count = await session.scalar(
        select(func.count()).where(
            Contact.campaign_id == campaign_id,
            Contact.status.in_(["completed", "interested", "declined", "callback_scheduled"])
        )
    )

    return CampaignResponse(
        **campaign.__dict__,
        total_contacts=contact_count or 0,
        completed_contacts=completed_count or 0,
    )


@router.get("/{campaign_id}/stats", response_model=CampaignStats)
async def get_campaign_stats(
    campaign_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get detailed campaign statistics"""
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    # Get status counts
    status_counts = {}
    result = await session.execute(
        select(Contact.status, func.count())
        .where(Contact.campaign_id == campaign_id)
        .group_by(Contact.status)
    )
    for status, count in result.all():
        status_counts[status] = count

    total = sum(status_counts.values())

    return CampaignStats(
        total_contacts=total,
        pending=status_counts.get("pending", 0),
        in_progress=status_counts.get("in_progress", 0),
        completed=status_counts.get("completed", 0),
        failed=status_counts.get("failed", 0),
        interested=status_counts.get("interested", 0),
        callback_scheduled=status_counts.get("callback_scheduled", 0),
        declined=status_counts.get("declined", 0),
        escalated=status_counts.get("escalated", 0),
    )


# Contact Endpoints
@router.post("/{campaign_id}/contacts", response_model=ContactResponse, status_code=201)
async def add_contact(
    campaign_id: UUID,
    contact: ContactCreate,
    session: AsyncSession = Depends(get_session),
):
    """Add a contact to a campaign"""
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    if campaign.status not in [CampaignStatus.DRAFT, CampaignStatus.PAUSED]:
        raise HTTPException(
            status_code=400,
            detail="Cannot add contacts to active or completed campaign"
        )

    db_contact = Contact(
        campaign_id=campaign_id,
        phone_number=contact.phone_number,
        name=contact.name,
        email=contact.email,
        policy_number=contact.policy_number,
        metadata=contact.metadata,
        status="pending",
    )

    session.add(db_contact)
    await session.commit()
    await session.refresh(db_contact)

    return ContactResponse(**db_contact.__dict__)


@router.post("/{campaign_id}/contacts/bulk", status_code=201)
async def bulk_upload_contacts(
    campaign_id: UUID,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
):
    """
    Bulk upload contacts from CSV file.

    CSV format: phone_number,name,email,policy_number
    """
    import csv
    import io

    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    if campaign.status not in [CampaignStatus.DRAFT, CampaignStatus.PAUSED]:
        raise HTTPException(
            status_code=400,
            detail="Cannot add contacts to active or completed campaign"
        )

    # Read CSV
    content = await file.read()
    text = content.decode("utf-8")
    reader = csv.DictReader(io.StringIO(text))

    contacts_added = 0
    errors = []

    for row_num, row in enumerate(reader, start=2):
        try:
            phone = row.get("phone_number", "").strip()
            if not phone:
                errors.append(f"Row {row_num}: Missing phone number")
                continue

            db_contact = Contact(
                campaign_id=campaign_id,
                phone_number=phone,
                name=row.get("name", "").strip() or None,
                email=row.get("email", "").strip() or None,
                policy_number=row.get("policy_number", "").strip() or None,
                metadata={k: v for k, v in row.items()
                         if k not in ["phone_number", "name", "email", "policy_number"]},
                status="pending",
            )
            session.add(db_contact)
            contacts_added += 1

        except Exception as e:
            errors.append(f"Row {row_num}: {str(e)}")

    await session.commit()

    return {
        "contacts_added": contacts_added,
        "errors": errors[:10],  # Return first 10 errors
        "total_errors": len(errors),
    }


@router.get("/{campaign_id}/contacts", response_model=PaginatedResponse)
async def list_contacts(
    campaign_id: UUID,
    status: Optional[str] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """List contacts in a campaign"""
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    query = select(Contact).where(Contact.campaign_id == campaign_id)

    if status:
        query = query.where(Contact.status == status)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await session.scalar(count_query)

    # Paginate
    query = query.offset((page - 1) * page_size).limit(page_size)
    query = query.order_by(Contact.created_at.desc())

    result = await session.execute(query)
    contacts = result.scalars().all()

    return PaginatedResponse(
        items=[ContactResponse(**c.__dict__) for c in contacts],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


@router.post("/{campaign_id}/start", response_model=CampaignResponse)
async def start_campaign(
    campaign_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """
    Start a campaign.

    Transitions campaign to ACTIVE status and begins processing contacts.
    """
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    if campaign.status not in [CampaignStatus.DRAFT, CampaignStatus.PAUSED]:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot start campaign in {campaign.status} status"
        )

    # Check if there are contacts
    contact_count = await session.scalar(
        select(func.count()).where(Contact.campaign_id == campaign_id)
    )

    if not contact_count:
        raise HTTPException(
            status_code=400,
            detail="Cannot start campaign with no contacts"
        )

    campaign.status = CampaignStatus.ACTIVE
    campaign.updated_at = datetime.utcnow()

    await session.commit()
    await session.refresh(campaign)

    logger.info(f"Started campaign: {campaign_id}")

    # TODO: Trigger campaign processor task

    return CampaignResponse(
        **campaign.__dict__,
        total_contacts=contact_count,
        completed_contacts=0,
    )


@router.post("/{campaign_id}/pause", response_model=CampaignResponse)
async def pause_campaign(
    campaign_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Pause an active campaign"""
    campaign = await session.get(Campaign, campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    if campaign.status != CampaignStatus.ACTIVE:
        raise HTTPException(
            status_code=400,
            detail="Can only pause active campaigns"
        )

    campaign.status = CampaignStatus.PAUSED
    campaign.updated_at = datetime.utcnow()

    await session.commit()
    await session.refresh(campaign)

    logger.info(f"Paused campaign: {campaign_id}")

    contact_count = await session.scalar(
        select(func.count()).where(Contact.campaign_id == campaign_id)
    )
    completed_count = await session.scalar(
        select(func.count()).where(
            Contact.campaign_id == campaign_id,
            Contact.status.in_(["completed", "interested", "declined", "callback_scheduled"])
        )
    )

    return CampaignResponse(
        **campaign.__dict__,
        total_contacts=contact_count or 0,
        completed_contacts=completed_count or 0,
    )
