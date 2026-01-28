"""Analytics endpoints"""
import logging
from datetime import datetime, timedelta
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select, func, and_, case
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models.database import get_session
from shared.models.tables import Call, Campaign, Contact, CallEvent
from shared.models.enums import CallStatus, CallOutcome

logger = logging.getLogger(__name__)

router = APIRouter()


# Response Models
class DashboardMetrics(BaseModel):
    """Real-time dashboard metrics"""
    total_calls_today: int
    active_calls: int
    completed_calls: int
    success_rate: float
    avg_call_duration: float
    calls_per_hour: float
    top_outcome: Optional[str]


class OutcomeBreakdown(BaseModel):
    """Outcome distribution"""
    outcome: str
    count: int
    percentage: float


class HourlyMetrics(BaseModel):
    """Hourly call metrics"""
    hour: int
    calls: int
    completed: int
    success_rate: float


class CampaignPerformance(BaseModel):
    """Campaign performance metrics"""
    campaign_id: UUID
    campaign_name: str
    total_contacts: int
    total_calls: int
    completed_calls: int
    interested: int
    callbacks: int
    declined: int
    escalated: int
    success_rate: float
    avg_duration: float
    estimated_hours_saved: float


class ROIMetrics(BaseModel):
    """Return on investment metrics"""
    total_calls: int
    total_minutes: float
    human_equivalent_hours: float
    estimated_cost_savings: float
    cost_per_call: float
    cost_per_successful_call: float


class TrendData(BaseModel):
    """Trend data point"""
    date: str
    calls: int
    success_rate: float
    avg_duration: float


# Endpoints
@router.get("/dashboard", response_model=DashboardMetrics)
async def get_dashboard_metrics(
    tenant_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """
    Get real-time dashboard metrics.

    Provides overview of today's call activity.
    """
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)

    # Total calls today
    total_today = await session.scalar(
        select(func.count())
        .select_from(Call)
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= today_start,
        )
    ) or 0

    # Active calls
    active = await session.scalar(
        select(func.count())
        .select_from(Call)
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.status == CallStatus.IN_PROGRESS,
        )
    ) or 0

    # Completed calls today
    completed = await session.scalar(
        select(func.count())
        .select_from(Call)
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= today_start,
            Call.status == CallStatus.COMPLETED,
        )
    ) or 0

    # Successful calls (interested or callback)
    successful = await session.scalar(
        select(func.count())
        .select_from(Call)
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= today_start,
            Call.outcome.in_([CallOutcome.INTERESTED, CallOutcome.CALLBACK_SCHEDULED]),
        )
    ) or 0

    success_rate = (successful / completed * 100) if completed > 0 else 0

    # Average duration
    avg_duration = await session.scalar(
        select(func.avg(Call.duration_seconds))
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= today_start,
            Call.duration_seconds.isnot(None),
        )
    ) or 0

    # Calls per hour
    hours_elapsed = max(1, (datetime.utcnow() - today_start).seconds / 3600)
    calls_per_hour = total_today / hours_elapsed

    # Top outcome
    top_outcome_result = await session.execute(
        select(Call.outcome, func.count().label("cnt"))
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= today_start,
            Call.outcome.isnot(None),
        )
        .group_by(Call.outcome)
        .order_by(func.count().desc())
        .limit(1)
    )
    top_outcome_row = top_outcome_result.first()
    top_outcome = top_outcome_row[0].value if top_outcome_row else None

    return DashboardMetrics(
        total_calls_today=total_today,
        active_calls=active,
        completed_calls=completed,
        success_rate=round(success_rate, 1),
        avg_call_duration=round(float(avg_duration), 1),
        calls_per_hour=round(calls_per_hour, 1),
        top_outcome=top_outcome,
    )


@router.get("/outcomes", response_model=List[OutcomeBreakdown])
async def get_outcome_breakdown(
    tenant_id: UUID,
    campaign_id: Optional[UUID] = None,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    session: AsyncSession = Depends(get_session),
):
    """Get call outcome distribution"""
    query = (
        select(Call.outcome, func.count().label("count"))
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.outcome.isnot(None),
        )
        .group_by(Call.outcome)
    )

    if campaign_id:
        query = query.where(Call.campaign_id == campaign_id)
    if from_date:
        query = query.where(Call.created_at >= from_date)
    if to_date:
        query = query.where(Call.created_at <= to_date)

    result = await session.execute(query)
    rows = result.all()

    total = sum(row[1] for row in rows)

    return [
        OutcomeBreakdown(
            outcome=row[0].value if row[0] else "unknown",
            count=row[1],
            percentage=round(row[1] / total * 100, 1) if total > 0 else 0,
        )
        for row in rows
    ]


@router.get("/hourly", response_model=List[HourlyMetrics])
async def get_hourly_metrics(
    tenant_id: UUID,
    date: Optional[datetime] = None,
    session: AsyncSession = Depends(get_session),
):
    """Get hourly call metrics for a specific day"""
    if not date:
        date = datetime.utcnow()

    day_start = date.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = day_start + timedelta(days=1)

    # Get hourly counts
    result = await session.execute(
        select(
            func.extract("hour", Call.created_at).label("hour"),
            func.count().label("calls"),
            func.count(case((Call.status == CallStatus.COMPLETED, 1))).label("completed"),
            func.count(
                case((Call.outcome.in_([CallOutcome.INTERESTED, CallOutcome.CALLBACK_SCHEDULED]), 1))
            ).label("successful"),
        )
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= day_start,
            Call.created_at < day_end,
        )
        .group_by(func.extract("hour", Call.created_at))
        .order_by(func.extract("hour", Call.created_at))
    )

    rows = result.all()

    return [
        HourlyMetrics(
            hour=int(row[0]),
            calls=row[1],
            completed=row[2],
            success_rate=round(row[3] / row[2] * 100, 1) if row[2] > 0 else 0,
        )
        for row in rows
    ]


@router.get("/campaigns", response_model=List[CampaignPerformance])
async def get_campaign_performance(
    tenant_id: UUID,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    session: AsyncSession = Depends(get_session),
):
    """Get performance metrics for all campaigns"""
    # Get campaigns
    campaigns_result = await session.execute(
        select(Campaign).where(Campaign.tenant_id == tenant_id)
    )
    campaigns = campaigns_result.scalars().all()

    results = []
    for campaign in campaigns:
        # Base query filters
        filters = [Call.campaign_id == campaign.id]
        if from_date:
            filters.append(Call.created_at >= from_date)
        if to_date:
            filters.append(Call.created_at <= to_date)

        # Total contacts
        total_contacts = await session.scalar(
            select(func.count()).where(Contact.campaign_id == campaign.id)
        ) or 0

        # Call counts
        total_calls = await session.scalar(
            select(func.count()).where(and_(*filters))
        ) or 0

        completed_calls = await session.scalar(
            select(func.count()).where(
                and_(*filters, Call.status == CallStatus.COMPLETED)
            )
        ) or 0

        # Outcome counts
        outcome_counts = {}
        for outcome in [CallOutcome.INTERESTED, CallOutcome.CALLBACK_SCHEDULED,
                       CallOutcome.DECLINED, CallOutcome.HUMAN_ESCALATION]:
            count = await session.scalar(
                select(func.count()).where(
                    and_(*filters, Call.outcome == outcome)
                )
            ) or 0
            outcome_counts[outcome] = count

        # Success rate
        successful = outcome_counts[CallOutcome.INTERESTED] + outcome_counts[CallOutcome.CALLBACK_SCHEDULED]
        success_rate = (successful / completed_calls * 100) if completed_calls > 0 else 0

        # Average duration
        avg_duration = await session.scalar(
            select(func.avg(Call.duration_seconds)).where(
                and_(*filters, Call.duration_seconds.isnot(None))
            )
        ) or 0

        # Estimated hours saved (assuming 5 min avg human call)
        total_minutes = await session.scalar(
            select(func.sum(Call.duration_seconds) / 60).where(
                and_(*filters, Call.duration_seconds.isnot(None))
            )
        ) or 0

        # Human equivalent = AI time + 30% overhead for context switching
        hours_saved = (total_minutes / 60) * 1.3

        results.append(CampaignPerformance(
            campaign_id=campaign.id,
            campaign_name=campaign.name,
            total_contacts=total_contacts,
            total_calls=total_calls,
            completed_calls=completed_calls,
            interested=outcome_counts[CallOutcome.INTERESTED],
            callbacks=outcome_counts[CallOutcome.CALLBACK_SCHEDULED],
            declined=outcome_counts[CallOutcome.DECLINED],
            escalated=outcome_counts[CallOutcome.HUMAN_ESCALATION],
            success_rate=round(success_rate, 1),
            avg_duration=round(float(avg_duration), 1),
            estimated_hours_saved=round(hours_saved, 1),
        ))

    return results


@router.get("/roi", response_model=ROIMetrics)
async def get_roi_metrics(
    tenant_id: UUID,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    human_cost_per_hour: float = Query(default=150.0, description="Human agent cost per hour in INR"),
    session: AsyncSession = Depends(get_session),
):
    """
    Calculate ROI metrics.

    Compares AI agent costs to human agent equivalent.
    """
    filters = [Campaign.tenant_id == tenant_id]
    if from_date:
        filters.append(Call.created_at >= from_date)
    if to_date:
        filters.append(Call.created_at <= to_date)

    # Total calls and minutes
    total_calls = await session.scalar(
        select(func.count())
        .select_from(Call)
        .join(Campaign)
        .where(and_(*filters))
    ) or 0

    total_seconds = await session.scalar(
        select(func.sum(Call.duration_seconds))
        .join(Campaign)
        .where(and_(*filters, Call.duration_seconds.isnot(None)))
    ) or 0

    total_minutes = total_seconds / 60

    # Successful calls
    successful_calls = await session.scalar(
        select(func.count())
        .select_from(Call)
        .join(Campaign)
        .where(
            and_(
                *filters,
                Call.outcome.in_([CallOutcome.INTERESTED, CallOutcome.CALLBACK_SCHEDULED])
            )
        )
    ) or 0

    # Human equivalent hours (AI minutes + 30% overhead)
    human_hours = (total_minutes / 60) * 1.3

    # Cost calculations
    # Assume average AI cost: INR 2 per minute (telephony + AI)
    ai_cost_per_minute = 2.0
    total_ai_cost = total_minutes * ai_cost_per_minute

    # Human equivalent cost
    human_cost = human_hours * human_cost_per_hour

    # Savings
    savings = human_cost - total_ai_cost

    # Per call costs
    cost_per_call = total_ai_cost / total_calls if total_calls > 0 else 0
    cost_per_successful = total_ai_cost / successful_calls if successful_calls > 0 else 0

    return ROIMetrics(
        total_calls=total_calls,
        total_minutes=round(total_minutes, 1),
        human_equivalent_hours=round(human_hours, 1),
        estimated_cost_savings=round(savings, 2),
        cost_per_call=round(cost_per_call, 2),
        cost_per_successful_call=round(cost_per_successful, 2),
    )


@router.get("/trends", response_model=List[TrendData])
async def get_trends(
    tenant_id: UUID,
    days: int = Query(default=30, ge=1, le=90),
    session: AsyncSession = Depends(get_session),
):
    """Get daily trends for the specified number of days"""
    start_date = datetime.utcnow() - timedelta(days=days)

    result = await session.execute(
        select(
            func.date(Call.created_at).label("date"),
            func.count().label("calls"),
            func.count(case((Call.status == CallStatus.COMPLETED, 1))).label("completed"),
            func.count(
                case((Call.outcome.in_([CallOutcome.INTERESTED, CallOutcome.CALLBACK_SCHEDULED]), 1))
            ).label("successful"),
            func.avg(Call.duration_seconds).label("avg_duration"),
        )
        .join(Campaign)
        .where(
            Campaign.tenant_id == tenant_id,
            Call.created_at >= start_date,
        )
        .group_by(func.date(Call.created_at))
        .order_by(func.date(Call.created_at))
    )

    rows = result.all()

    return [
        TrendData(
            date=str(row[0]),
            calls=row[1],
            success_rate=round(row[3] / row[2] * 100, 1) if row[2] > 0 else 0,
            avg_duration=round(float(row[4] or 0), 1),
        )
        for row in rows
    ]


@router.get("/intents")
async def get_intent_distribution(
    tenant_id: UUID,
    campaign_id: Optional[UUID] = None,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    session: AsyncSession = Depends(get_session),
):
    """Get distribution of detected intents across calls"""
    filters = [Campaign.tenant_id == tenant_id]
    if campaign_id:
        filters.append(Call.campaign_id == campaign_id)
    if from_date:
        filters.append(CallEvent.timestamp >= from_date)
    if to_date:
        filters.append(CallEvent.timestamp <= to_date)

    # Get intent events
    result = await session.execute(
        select(
            CallEvent.event_data["intent"].astext.label("intent"),
            func.count().label("count"),
        )
        .join(Call)
        .join(Campaign)
        .where(
            and_(
                *filters,
                CallEvent.event_type == "intent_classified",
            )
        )
        .group_by(CallEvent.event_data["intent"].astext)
        .order_by(func.count().desc())
    )

    rows = result.all()
    total = sum(row[1] for row in rows)

    return [
        {
            "intent": row[0],
            "count": row[1],
            "percentage": round(row[1] / total * 100, 1) if total > 0 else 0,
        }
        for row in rows
    ]
