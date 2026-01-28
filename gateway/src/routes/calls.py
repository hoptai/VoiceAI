"""Call management endpoints"""
import logging
from datetime import datetime
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models.database import get_session
from shared.models.tables import Call, CallEvent, Contact, Campaign
from shared.models.enums import CallStatus, CallOutcome

logger = logging.getLogger(__name__)

router = APIRouter()


# Response Models
class CallEventResponse(BaseModel):
    """Call event response"""
    id: UUID
    event_type: str
    event_data: dict
    timestamp: datetime

    class Config:
        from_attributes = True


class CallResponse(BaseModel):
    """Call response"""
    id: UUID
    campaign_id: UUID
    contact_id: UUID
    provider_call_id: Optional[str]
    status: CallStatus
    outcome: Optional[CallOutcome]
    duration_seconds: Optional[int]
    recording_url: Optional[str]
    transcript_summary: Optional[str]
    started_at: Optional[datetime]
    ended_at: Optional[datetime]
    created_at: datetime

    class Config:
        from_attributes = True


class CallDetailResponse(CallResponse):
    """Detailed call response with events and transcript"""
    events: List[CallEventResponse]
    full_transcript: Optional[str]
    sentiment_score: Optional[float]
    confidence_score: Optional[float]


class CallTranscript(BaseModel):
    """Call transcript"""
    call_id: UUID
    turns: List[dict]
    summary: Optional[str]


class PaginatedResponse(BaseModel):
    """Paginated response wrapper"""
    items: List
    total: int
    page: int
    page_size: int
    total_pages: int


# Endpoints
@router.get("", response_model=PaginatedResponse)
async def list_calls(
    campaign_id: Optional[UUID] = None,
    contact_id: Optional[UUID] = None,
    status: Optional[CallStatus] = None,
    outcome: Optional[CallOutcome] = None,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    """
    List calls with filtering.

    Supports filtering by campaign, contact, status, outcome, and date range.
    """
    query = select(Call)

    if campaign_id:
        query = query.where(Call.campaign_id == campaign_id)
    if contact_id:
        query = query.where(Call.contact_id == contact_id)
    if status:
        query = query.where(Call.status == status)
    if outcome:
        query = query.where(Call.outcome == outcome)
    if from_date:
        query = query.where(Call.created_at >= from_date)
    if to_date:
        query = query.where(Call.created_at <= to_date)

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = await session.scalar(count_query)

    # Paginate
    query = query.offset((page - 1) * page_size).limit(page_size)
    query = query.order_by(Call.created_at.desc())

    result = await session.execute(query)
    calls = result.scalars().all()

    return PaginatedResponse(
        items=[CallResponse(**c.__dict__) for c in calls],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=(total + page_size - 1) // page_size,
    )


@router.get("/{call_id}", response_model=CallDetailResponse)
async def get_call(
    call_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get detailed call information including events and transcript"""
    call = await session.get(Call, call_id)

    if not call:
        raise HTTPException(status_code=404, detail="Call not found")

    # Get events
    events_result = await session.execute(
        select(CallEvent)
        .where(CallEvent.call_id == call_id)
        .order_by(CallEvent.timestamp.asc())
    )
    events = events_result.scalars().all()

    # Build transcript from events
    transcript_turns = []
    for event in events:
        if event.event_type in ["user_speech", "agent_speech"]:
            transcript_turns.append({
                "speaker": "user" if event.event_type == "user_speech" else "agent",
                "text": event.event_data.get("text", ""),
                "timestamp": event.timestamp.isoformat(),
            })

    return CallDetailResponse(
        **call.__dict__,
        events=[CallEventResponse(**e.__dict__) for e in events],
        full_transcript="\n".join(
            f"[{t['speaker']}]: {t['text']}" for t in transcript_turns
        ) if transcript_turns else None,
        sentiment_score=call.metadata.get("sentiment_score") if call.metadata else None,
        confidence_score=call.metadata.get("confidence_score") if call.metadata else None,
    )


@router.get("/{call_id}/transcript", response_model=CallTranscript)
async def get_call_transcript(
    call_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get full call transcript with turn-by-turn details"""
    call = await session.get(Call, call_id)

    if not call:
        raise HTTPException(status_code=404, detail="Call not found")

    # Get speech events
    events_result = await session.execute(
        select(CallEvent)
        .where(
            CallEvent.call_id == call_id,
            CallEvent.event_type.in_(["user_speech", "agent_speech"])
        )
        .order_by(CallEvent.timestamp.asc())
    )
    events = events_result.scalars().all()

    turns = []
    for event in events:
        turns.append({
            "speaker": "user" if event.event_type == "user_speech" else "agent",
            "text": event.event_data.get("text", ""),
            "timestamp": event.timestamp.isoformat(),
            "confidence": event.event_data.get("confidence"),
            "intent": event.event_data.get("intent"),
            "sentiment": event.event_data.get("sentiment"),
        })

    return CallTranscript(
        call_id=call_id,
        turns=turns,
        summary=call.transcript_summary,
    )


@router.get("/{call_id}/events", response_model=List[CallEventResponse])
async def get_call_events(
    call_id: UUID,
    event_type: Optional[str] = None,
    session: AsyncSession = Depends(get_session),
):
    """Get all events for a call"""
    call = await session.get(Call, call_id)

    if not call:
        raise HTTPException(status_code=404, detail="Call not found")

    query = select(CallEvent).where(CallEvent.call_id == call_id)

    if event_type:
        query = query.where(CallEvent.event_type == event_type)

    query = query.order_by(CallEvent.timestamp.asc())

    result = await session.execute(query)
    events = result.scalars().all()

    return [CallEventResponse(**e.__dict__) for e in events]


@router.post("/{call_id}/retry", response_model=CallResponse)
async def retry_call(
    call_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """
    Retry a failed call.

    Creates a new call attempt for the same contact.
    """
    original_call = await session.get(Call, call_id)

    if not original_call:
        raise HTTPException(status_code=404, detail="Call not found")

    if original_call.status not in [CallStatus.FAILED, CallStatus.NO_ANSWER]:
        raise HTTPException(
            status_code=400,
            detail="Can only retry failed or unanswered calls"
        )

    # Get contact and campaign
    contact = await session.get(Contact, original_call.contact_id)
    campaign = await session.get(Campaign, original_call.campaign_id)

    if not contact or not campaign:
        raise HTTPException(status_code=404, detail="Contact or campaign not found")

    # Check retry limit
    if contact.attempts >= campaign.max_attempts:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum retry attempts ({campaign.max_attempts}) reached"
        )

    # Create new call
    new_call = Call(
        campaign_id=original_call.campaign_id,
        contact_id=original_call.contact_id,
        status=CallStatus.PENDING,
        metadata={"retry_of": str(original_call.id)},
    )

    session.add(new_call)

    # Update contact
    contact.attempts += 1
    contact.status = "pending"
    contact.next_attempt_at = datetime.utcnow()

    await session.commit()
    await session.refresh(new_call)

    logger.info(f"Created retry call {new_call.id} for original call {call_id}")

    return CallResponse(**new_call.__dict__)


@router.get("/{call_id}/recording")
async def get_call_recording(
    call_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get call recording URL"""
    call = await session.get(Call, call_id)

    if not call:
        raise HTTPException(status_code=404, detail="Call not found")

    if not call.recording_url:
        raise HTTPException(status_code=404, detail="No recording available")

    return {"recording_url": call.recording_url}


class ManualCallRequest(BaseModel):
    """Manual call initiation request"""
    campaign_id: UUID
    phone_number: str
    name: Optional[str] = None
    metadata: dict = Field(default_factory=dict)


@router.post("/initiate", response_model=CallResponse, status_code=201)
async def initiate_manual_call(
    request: ManualCallRequest,
    session: AsyncSession = Depends(get_session),
):
    """
    Manually initiate a call outside of campaign flow.

    Useful for testing or one-off calls.
    """
    campaign = await session.get(Campaign, request.campaign_id)

    if not campaign:
        raise HTTPException(status_code=404, detail="Campaign not found")

    # Create or find contact
    contact_result = await session.execute(
        select(Contact).where(
            Contact.campaign_id == request.campaign_id,
            Contact.phone_number == request.phone_number,
        )
    )
    contact = contact_result.scalar_one_or_none()

    if not contact:
        contact = Contact(
            campaign_id=request.campaign_id,
            phone_number=request.phone_number,
            name=request.name,
            metadata=request.metadata,
            status="pending",
        )
        session.add(contact)
        await session.flush()

    # Create call
    call = Call(
        campaign_id=request.campaign_id,
        contact_id=contact.id,
        status=CallStatus.PENDING,
        metadata={"manual_initiation": True, **request.metadata},
    )

    session.add(call)
    await session.commit()
    await session.refresh(call)

    logger.info(f"Manually initiated call {call.id} to {request.phone_number}")

    # TODO: Trigger call processor

    return CallResponse(**call.__dict__)
