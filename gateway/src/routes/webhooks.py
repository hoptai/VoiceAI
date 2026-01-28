"""Telephony provider webhook handlers"""
import hashlib
import hmac
import logging
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Header, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from shared.config import get_settings
from shared.models.database import get_session
from shared.models.tables import Call, CallEvent, Contact
from shared.models.enums import CallStatus, CallOutcome

logger = logging.getLogger(__name__)
settings = get_settings()

router = APIRouter()


# Twilio Webhook Models
class TwilioCallStatusCallback(BaseModel):
    """Twilio call status callback"""
    CallSid: str
    CallStatus: str
    From: Optional[str] = None
    To: Optional[str] = None
    Direction: Optional[str] = None
    CallDuration: Optional[str] = None
    RecordingUrl: Optional[str] = None
    RecordingSid: Optional[str] = None


class TwilioRecordingCallback(BaseModel):
    """Twilio recording status callback"""
    RecordingSid: str
    RecordingUrl: str
    RecordingStatus: str
    RecordingDuration: Optional[str] = None
    CallSid: str


# Exotel Webhook Models
class ExotelCallStatusCallback(BaseModel):
    """Exotel passthru call status callback"""
    CallSid: str
    Status: str
    From: Optional[str] = None
    To: Optional[str] = None
    Direction: Optional[str] = None
    Duration: Optional[str] = None
    RecordingUrl: Optional[str] = None
    StartTime: Optional[str] = None
    EndTime: Optional[str] = None


def verify_twilio_signature(
    request_url: str,
    params: dict,
    signature: str,
    auth_token: str,
) -> bool:
    """Verify Twilio webhook signature"""
    # Sort params and create string
    s = request_url
    for key in sorted(params.keys()):
        s += key + str(params[key])

    # Compute signature
    computed = hmac.new(
        auth_token.encode("utf-8"),
        s.encode("utf-8"),
        hashlib.sha1,
    ).digest()

    import base64
    computed_signature = base64.b64encode(computed).decode("utf-8")

    return hmac.compare_digest(signature, computed_signature)


# Twilio Webhooks
@router.post("/twilio/status")
async def twilio_status_callback(
    callback: TwilioCallStatusCallback,
    request: Request,
    x_twilio_signature: Optional[str] = Header(None),
    session: AsyncSession = Depends(get_session),
):
    """
    Handle Twilio call status callbacks.

    Maps Twilio statuses to internal call states.
    """
    # TODO: Verify signature in production
    # if settings.environment == "production":
    #     if not verify_twilio_signature(...):
    #         raise HTTPException(status_code=401, detail="Invalid signature")

    logger.info(f"Twilio status callback: {callback.CallSid} -> {callback.CallStatus}")

    # Find call by provider ID
    result = await session.execute(
        select(Call).where(Call.provider_call_id == callback.CallSid)
    )
    call = result.scalar_one_or_none()

    if not call:
        logger.warning(f"Call not found for Twilio SID: {callback.CallSid}")
        return {"status": "ignored", "reason": "call_not_found"}

    # Map Twilio status to internal status
    status_map = {
        "queued": CallStatus.PENDING,
        "ringing": CallStatus.RINGING,
        "in-progress": CallStatus.IN_PROGRESS,
        "completed": CallStatus.COMPLETED,
        "busy": CallStatus.BUSY,
        "no-answer": CallStatus.NO_ANSWER,
        "canceled": CallStatus.CANCELLED,
        "failed": CallStatus.FAILED,
    }

    new_status = status_map.get(callback.CallStatus.lower())
    if new_status:
        call.status = new_status

    # Handle completion
    if callback.CallStatus.lower() == "completed":
        call.ended_at = datetime.utcnow()
        if callback.CallDuration:
            call.duration_seconds = int(callback.CallDuration)
        if callback.RecordingUrl:
            call.recording_url = callback.RecordingUrl

    # Record event
    event = CallEvent(
        call_id=call.id,
        event_type="provider_status",
        event_data={
            "provider": "twilio",
            "status": callback.CallStatus,
            "raw": callback.model_dump(),
        },
    )
    session.add(event)

    await session.commit()

    return {"status": "processed", "call_id": str(call.id)}


@router.post("/twilio/recording")
async def twilio_recording_callback(
    callback: TwilioRecordingCallback,
    session: AsyncSession = Depends(get_session),
):
    """Handle Twilio recording status callbacks"""
    logger.info(f"Twilio recording callback: {callback.RecordingSid} -> {callback.RecordingStatus}")

    # Find call
    result = await session.execute(
        select(Call).where(Call.provider_call_id == callback.CallSid)
    )
    call = result.scalar_one_or_none()

    if not call:
        logger.warning(f"Call not found for recording callback: {callback.CallSid}")
        return {"status": "ignored"}

    if callback.RecordingStatus == "completed":
        call.recording_url = callback.RecordingUrl

        event = CallEvent(
            call_id=call.id,
            event_type="recording_ready",
            event_data={
                "recording_url": callback.RecordingUrl,
                "recording_sid": callback.RecordingSid,
                "duration": callback.RecordingDuration,
            },
        )
        session.add(event)
        await session.commit()

    return {"status": "processed"}


@router.post("/twilio/voice")
async def twilio_voice_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """
    Handle incoming Twilio voice webhooks for real-time conversation.

    Returns TwiML for call flow control.
    """
    from fastapi.responses import Response

    form_data = await request.form()
    call_sid = form_data.get("CallSid")

    logger.info(f"Twilio voice webhook for: {call_sid}")

    # Find call
    result = await session.execute(
        select(Call).where(Call.provider_call_id == call_sid)
    )
    call = result.scalar_one_or_none()

    if not call:
        # Return hangup TwiML
        twiml = """<?xml version="1.0" encoding="UTF-8"?>
        <Response>
            <Say>Sorry, we could not process your call.</Say>
            <Hangup/>
        </Response>"""
        return Response(content=twiml, media_type="application/xml")

    # Return WebSocket connect TwiML for real-time audio
    # This connects to our conversation service
    websocket_url = f"wss://{settings.api_host}/ws/call/{call.id}"

    twiml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Response>
        <Connect>
            <Stream url="{websocket_url}">
                <Parameter name="call_id" value="{call.id}"/>
            </Stream>
        </Connect>
    </Response>"""

    return Response(content=twiml, media_type="application/xml")


# Exotel Webhooks
@router.post("/exotel/status")
async def exotel_status_callback(
    callback: ExotelCallStatusCallback,
    session: AsyncSession = Depends(get_session),
):
    """
    Handle Exotel call status callbacks.

    Maps Exotel statuses to internal call states.
    """
    logger.info(f"Exotel status callback: {callback.CallSid} -> {callback.Status}")

    # Find call
    result = await session.execute(
        select(Call).where(Call.provider_call_id == callback.CallSid)
    )
    call = result.scalar_one_or_none()

    if not call:
        logger.warning(f"Call not found for Exotel SID: {callback.CallSid}")
        return {"status": "ignored", "reason": "call_not_found"}

    # Map Exotel status to internal status
    status_map = {
        "queued": CallStatus.PENDING,
        "ringing": CallStatus.RINGING,
        "in-progress": CallStatus.IN_PROGRESS,
        "completed": CallStatus.COMPLETED,
        "busy": CallStatus.BUSY,
        "no-answer": CallStatus.NO_ANSWER,
        "canceled": CallStatus.CANCELLED,
        "failed": CallStatus.FAILED,
    }

    new_status = status_map.get(callback.Status.lower())
    if new_status:
        call.status = new_status

    # Handle completion
    if callback.Status.lower() == "completed":
        call.ended_at = datetime.utcnow()
        if callback.Duration:
            call.duration_seconds = int(callback.Duration)
        if callback.RecordingUrl:
            call.recording_url = callback.RecordingUrl

    # Record event
    event = CallEvent(
        call_id=call.id,
        event_type="provider_status",
        event_data={
            "provider": "exotel",
            "status": callback.Status,
            "raw": callback.model_dump(),
        },
    )
    session.add(event)

    await session.commit()

    return {"status": "processed", "call_id": str(call.id)}


@router.post("/exotel/passthru")
async def exotel_passthru_webhook(
    request: Request,
    session: AsyncSession = Depends(get_session),
):
    """
    Handle Exotel passthru app webhooks.

    Returns ExoML for call flow control.
    """
    from fastapi.responses import Response

    form_data = await request.form()
    call_sid = form_data.get("CallSid")

    logger.info(f"Exotel passthru webhook for: {call_sid}")

    # Find call
    result = await session.execute(
        select(Call).where(Call.provider_call_id == call_sid)
    )
    call = result.scalar_one_or_none()

    if not call:
        # Return hangup ExoML
        exoml = """<?xml version="1.0" encoding="UTF-8"?>
        <Response>
            <Say>Sorry, we could not process your call.</Say>
            <Hangup/>
        </Response>"""
        return Response(content=exoml, media_type="application/xml")

    # Return WebSocket connect for real-time audio streaming
    websocket_url = f"wss://{settings.api_host}/ws/call/{call.id}"

    exoml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <Response>
        <Connect>
            <Stream url="{websocket_url}"/>
        </Connect>
    </Response>"""

    return Response(content=exoml, media_type="application/xml")


# Internal Webhooks (for service-to-service communication)
class CallOutcomeUpdate(BaseModel):
    """Call outcome update from conversation service"""
    call_id: UUID
    outcome: CallOutcome
    transcript_summary: Optional[str] = None
    sentiment_score: Optional[float] = None
    confidence_score: Optional[float] = None
    callback_scheduled_at: Optional[datetime] = None
    escalation_reason: Optional[str] = None
    metadata: dict = {}


@router.post("/internal/call-outcome")
async def update_call_outcome(
    update: CallOutcomeUpdate,
    session: AsyncSession = Depends(get_session),
):
    """
    Internal webhook to update call outcome from conversation service.

    Called when a call completes with a determined outcome.
    """
    call = await session.get(Call, update.call_id)

    if not call:
        raise HTTPException(status_code=404, detail="Call not found")

    call.outcome = update.outcome
    call.transcript_summary = update.transcript_summary

    # Update metadata
    if call.metadata is None:
        call.metadata = {}
    call.metadata.update({
        "sentiment_score": update.sentiment_score,
        "confidence_score": update.confidence_score,
        **update.metadata,
    })

    # Update contact status based on outcome
    contact = await session.get(Contact, call.contact_id)
    if contact:
        outcome_to_status = {
            CallOutcome.INTERESTED: "interested",
            CallOutcome.CALLBACK_SCHEDULED: "callback_scheduled",
            CallOutcome.DECLINED: "declined",
            CallOutcome.HUMAN_ESCALATION: "escalated",
            CallOutcome.COMPLETED: "completed",
            CallOutcome.VOICEMAIL: "voicemail",
            CallOutcome.WRONG_NUMBER: "wrong_number",
        }
        contact.status = outcome_to_status.get(update.outcome, "completed")

        if update.callback_scheduled_at:
            contact.next_attempt_at = update.callback_scheduled_at

    # Record event
    event = CallEvent(
        call_id=call.id,
        event_type="outcome_determined",
        event_data={
            "outcome": update.outcome.value,
            "sentiment_score": update.sentiment_score,
            "confidence_score": update.confidence_score,
        },
    )
    session.add(event)

    await session.commit()

    logger.info(f"Updated call {call.id} outcome to {update.outcome}")

    return {"status": "updated", "call_id": str(call.id)}
