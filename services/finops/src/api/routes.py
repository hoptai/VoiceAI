"""FinOps API routes"""
import logging
from datetime import datetime, date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from shared.models.database import get_session
from ..tracking import CostTracker
from ..budgets import BudgetManager
from ..reports import ReportGenerator
from ..models import CostEvent, Budget, CostAlert

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/finops", tags=["FinOps"])


# Request/Response Models
class CostEventCreate(BaseModel):
    """Create cost event request"""
    service_type: str
    provider: str
    usage_quantity: float
    usage_unit: str
    unit_cost: float
    currency: str = "USD"
    campaign_id: Optional[UUID] = None
    call_id: Optional[UUID] = None
    resource_id: Optional[str] = None
    tags: dict = Field(default_factory=dict)


class CostEventResponse(BaseModel):
    """Cost event response"""
    id: UUID
    timestamp: datetime
    tenant_id: UUID
    service_type: str
    provider: str
    usage_quantity: float
    usage_unit: str
    total_cost: float
    currency: str

    class Config:
        from_attributes = True


class BudgetCreate(BaseModel):
    """Create budget request"""
    name: str
    budget_type: str = Field(..., pattern="^(monthly|campaign|daily)$")
    budget_amount: float
    currency: str = "INR"
    campaign_id: Optional[UUID] = None
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    alert_50: bool = True
    alert_80: bool = True
    alert_100: bool = True
    auto_pause: bool = False


class BudgetUpdate(BaseModel):
    """Update budget request"""
    name: Optional[str] = None
    budget_amount: Optional[float] = None
    alert_threshold_50: Optional[bool] = None
    alert_threshold_80: Optional[bool] = None
    alert_threshold_100: Optional[bool] = None
    auto_pause_on_exceed: Optional[bool] = None
    is_active: Optional[bool] = None


class BudgetResponse(BaseModel):
    """Budget response"""
    id: UUID
    tenant_id: UUID
    name: str
    budget_type: str
    budget_amount: float
    currency: str
    period_start: date
    period_end: date
    spent_amount: float
    is_active: bool

    class Config:
        from_attributes = True


class AlertResponse(BaseModel):
    """Cost alert response"""
    id: UUID
    budget_id: UUID
    alert_type: str
    threshold_percent: Optional[int]
    current_spend: float
    budget_amount: float
    message: Optional[str]
    acknowledged: bool
    created_at: datetime

    class Config:
        from_attributes = True


class CostBreakdown(BaseModel):
    """Cost breakdown item"""
    dimension: str
    total_cost: float
    percentage: Optional[float] = None


class ROIMetrics(BaseModel):
    """ROI metrics response"""
    period_start: date
    period_end: date
    total_calls: int
    total_minutes: float
    ai_cost: float
    human_equivalent_cost: float
    savings: float
    roi_percent: float


class Recommendation(BaseModel):
    """Optimization recommendation"""
    category: str
    priority: str
    title: str
    description: str
    potential_savings: float


# Cost Tracking Endpoints
@router.post("/costs", response_model=CostEventResponse, status_code=201)
async def record_cost_event(
    tenant_id: UUID,
    event: CostEventCreate,
    session: AsyncSession = Depends(get_session),
):
    """
    Record a cost event.

    Tracks individual billable usage for cost analysis.
    """
    tracker = CostTracker(session)

    cost_event = await tracker.record_cost(
        tenant_id=tenant_id,
        service_type=event.service_type,
        provider=event.provider,
        usage_quantity=Decimal(str(event.usage_quantity)),
        usage_unit=event.usage_unit,
        unit_cost=Decimal(str(event.unit_cost)),
        currency=event.currency,
        campaign_id=event.campaign_id,
        call_id=event.call_id,
        resource_id=event.resource_id,
        tags=event.tags,
    )

    await session.commit()

    return CostEventResponse(
        id=cost_event.id,
        timestamp=cost_event.timestamp,
        tenant_id=cost_event.tenant_id,
        service_type=cost_event.service_type,
        provider=cost_event.provider,
        usage_quantity=float(cost_event.usage_quantity),
        usage_unit=cost_event.usage_unit,
        total_cost=float(cost_event.total_cost),
        currency=cost_event.currency,
    )


@router.get("/costs/realtime")
async def get_realtime_costs(
    tenant_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """
    Get real-time cost metrics.

    Returns today's costs and current month summary.
    """
    tracker = CostTracker(session)
    report_gen = ReportGenerator(session)

    today = datetime.utcnow().date()
    month_start = today.replace(day=1)

    # Today's spend
    today_spend = await tracker.get_tenant_spend(
        tenant_id=tenant_id,
        start_date=datetime.combine(today, datetime.min.time()),
        end_date=datetime.combine(today, datetime.max.time()),
    )

    # Month spend
    month_spend = await tracker.get_tenant_spend(
        tenant_id=tenant_id,
        start_date=datetime.combine(month_start, datetime.min.time()),
        end_date=datetime.combine(today, datetime.max.time()),
    )

    # Forecast
    forecast = await report_gen.get_cost_forecast(tenant_id)

    return {
        "timestamp": datetime.utcnow().isoformat(),
        "today": {
            "total": sum(float(v) for v in today_spend.values()),
            "by_service": {k: float(v) for k, v in today_spend.items()},
        },
        "month_to_date": {
            "total": sum(float(v) for v in month_spend.values()),
            "by_service": {k: float(v) for k, v in month_spend.items()},
        },
        "forecast": forecast,
    }


@router.get("/costs/breakdown")
async def get_cost_breakdown(
    tenant_id: UUID,
    from_date: date = Query(default=None),
    to_date: date = Query(default=None),
    group_by: str = Query(default="service", pattern="^(service|provider|campaign|day)$"),
    session: AsyncSession = Depends(get_session),
):
    """
    Get detailed cost breakdown.

    Supports grouping by service, provider, campaign, or day.
    """
    if not from_date:
        from_date = datetime.utcnow().date() - timedelta(days=30)
    if not to_date:
        to_date = datetime.utcnow().date()

    report_gen = ReportGenerator(session)

    breakdown = await report_gen.get_cost_breakdown(
        tenant_id=tenant_id,
        start_date=from_date,
        end_date=to_date,
        group_by=group_by,
    )

    # Calculate percentages
    total = sum(item.get("total_cost", 0) for item in breakdown)
    for item in breakdown:
        item["percentage"] = round(item["total_cost"] / total * 100, 1) if total > 0 else 0

    return {
        "period": {"from": from_date.isoformat(), "to": to_date.isoformat()},
        "group_by": group_by,
        "total_cost": total,
        "breakdown": breakdown,
    }


# Budget Endpoints
@router.post("/budgets", response_model=BudgetResponse, status_code=201)
async def create_budget(
    tenant_id: UUID,
    budget: BudgetCreate,
    session: AsyncSession = Depends(get_session),
):
    """Create a new budget"""
    manager = BudgetManager(session)

    db_budget = await manager.create_budget(
        tenant_id=tenant_id,
        name=budget.name,
        budget_type=budget.budget_type,
        budget_amount=Decimal(str(budget.budget_amount)),
        currency=budget.currency,
        campaign_id=budget.campaign_id,
        period_start=budget.period_start,
        period_end=budget.period_end,
        alert_50=budget.alert_50,
        alert_80=budget.alert_80,
        alert_100=budget.alert_100,
        auto_pause=budget.auto_pause,
    )

    await session.commit()

    return BudgetResponse(
        id=db_budget.id,
        tenant_id=db_budget.tenant_id,
        name=db_budget.name,
        budget_type=db_budget.budget_type,
        budget_amount=float(db_budget.budget_amount),
        currency=db_budget.currency,
        period_start=db_budget.period_start,
        period_end=db_budget.period_end,
        spent_amount=float(db_budget.spent_amount or 0),
        is_active=db_budget.is_active,
    )


@router.get("/budgets", response_model=List[BudgetResponse])
async def list_budgets(
    tenant_id: UUID,
    active_only: bool = True,
    session: AsyncSession = Depends(get_session),
):
    """List all budgets for a tenant"""
    manager = BudgetManager(session)

    budgets = await manager.get_tenant_budgets(
        tenant_id=tenant_id,
        active_only=active_only,
    )

    return [
        BudgetResponse(
            id=b.id,
            tenant_id=b.tenant_id,
            name=b.name,
            budget_type=b.budget_type,
            budget_amount=float(b.budget_amount),
            currency=b.currency,
            period_start=b.period_start,
            period_end=b.period_end,
            spent_amount=float(b.spent_amount or 0),
            is_active=b.is_active,
        )
        for b in budgets
    ]


@router.get("/budgets/{budget_id}")
async def get_budget_status(
    budget_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get detailed budget status including utilization"""
    manager = BudgetManager(session)

    try:
        status = await manager.get_budget_status(budget_id)
        return status
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/budgets/{budget_id}", response_model=BudgetResponse)
async def update_budget(
    budget_id: UUID,
    update: BudgetUpdate,
    session: AsyncSession = Depends(get_session),
):
    """Update budget settings"""
    manager = BudgetManager(session)

    try:
        budget = await manager.update_budget(
            budget_id=budget_id,
            **update.model_dump(exclude_unset=True),
        )
        await session.commit()

        return BudgetResponse(
            id=budget.id,
            tenant_id=budget.tenant_id,
            name=budget.name,
            budget_type=budget.budget_type,
            budget_amount=float(budget.budget_amount),
            currency=budget.currency,
            period_start=budget.period_start,
            period_end=budget.period_end,
            spent_amount=float(budget.spent_amount or 0),
            is_active=budget.is_active,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/budgets/{budget_id}", status_code=204)
async def deactivate_budget(
    budget_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Deactivate a budget"""
    manager = BudgetManager(session)
    await manager.deactivate_budget(budget_id)
    await session.commit()


# Alerts Endpoints
@router.get("/alerts", response_model=List[AlertResponse])
async def get_alerts(
    tenant_id: UUID,
    unacknowledged_only: bool = False,
    limit: int = Query(default=50, le=100),
    session: AsyncSession = Depends(get_session),
):
    """Get cost alerts for a tenant"""
    manager = BudgetManager(session)

    alerts = await manager.get_alerts(
        tenant_id=tenant_id,
        unacknowledged_only=unacknowledged_only,
        limit=limit,
    )

    return [
        AlertResponse(
            id=a.id,
            budget_id=a.budget_id,
            alert_type=a.alert_type,
            threshold_percent=a.threshold_percent,
            current_spend=float(a.current_spend),
            budget_amount=float(a.budget_amount),
            message=a.message,
            acknowledged=a.acknowledged,
            created_at=a.created_at,
        )
        for a in alerts
    ]


@router.post("/alerts/{alert_id}/acknowledge", status_code=204)
async def acknowledge_alert(
    alert_id: UUID,
    acknowledged_by: str,
    session: AsyncSession = Depends(get_session),
):
    """Acknowledge a cost alert"""
    manager = BudgetManager(session)
    await manager.acknowledge_alert(alert_id, acknowledged_by)
    await session.commit()


# Reports Endpoints
@router.get("/roi")
async def calculate_roi(
    tenant_id: UUID,
    from_date: date = Query(default=None),
    to_date: date = Query(default=None),
    human_cost_per_hour: float = Query(default=150.0),
    session: AsyncSession = Depends(get_session),
):
    """
    Calculate ROI metrics.

    Compares AI agent costs to human agent equivalent.
    """
    if not from_date:
        from_date = datetime.utcnow().date() - timedelta(days=30)
    if not to_date:
        to_date = datetime.utcnow().date()

    report_gen = ReportGenerator(session)

    roi = await report_gen.calculate_roi(
        tenant_id=tenant_id,
        start_date=from_date,
        end_date=to_date,
        human_cost_per_hour=Decimal(str(human_cost_per_hour)),
    )

    return roi


@router.get("/forecast")
async def get_cost_forecast(
    tenant_id: UUID,
    days: int = Query(default=30, ge=1, le=90),
    session: AsyncSession = Depends(get_session),
):
    """Forecast costs for the next N days"""
    report_gen = ReportGenerator(session)

    forecast = await report_gen.get_cost_forecast(
        tenant_id=tenant_id,
        forecast_days=days,
    )

    return forecast


@router.get("/recommendations", response_model=List[Recommendation])
async def get_recommendations(
    tenant_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get cost optimization recommendations"""
    report_gen = ReportGenerator(session)

    recommendations = await report_gen.get_optimization_recommendations(tenant_id)

    return [
        Recommendation(**r)
        for r in recommendations
    ]


# Call Cost Endpoint
@router.get("/calls/{call_id}/cost")
async def get_call_cost(
    call_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    """Get total cost for a specific call"""
    tracker = CostTracker(session)

    total_cost = await tracker.get_call_cost(call_id)

    return {
        "call_id": str(call_id),
        "total_cost": float(total_cost),
    }
