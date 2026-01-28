"""Budget management service"""
import logging
from datetime import datetime, date, timedelta
from decimal import Decimal
from typing import List, Optional
from uuid import UUID

from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Budget, CostEvent, CostAlert

logger = logging.getLogger(__name__)


class BudgetManager:
    """
    Budget management service.

    Handles budget creation, tracking, and reporting.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def create_budget(
        self,
        tenant_id: UUID,
        name: str,
        budget_type: str,
        budget_amount: Decimal,
        currency: str = "INR",
        campaign_id: Optional[UUID] = None,
        period_start: Optional[date] = None,
        period_end: Optional[date] = None,
        alert_50: bool = True,
        alert_80: bool = True,
        alert_100: bool = True,
        auto_pause: bool = False,
    ) -> Budget:
        """
        Create a new budget.

        Args:
            tenant_id: Tenant identifier
            name: Budget name
            budget_type: Type (monthly, campaign, daily)
            budget_amount: Budget limit
            currency: Currency code
            campaign_id: Optional campaign for campaign-specific budget
            period_start: Period start date
            period_end: Period end date
            alert_50: Enable 50% threshold alert
            alert_80: Enable 80% threshold alert
            alert_100: Enable 100% threshold alert
            auto_pause: Auto-pause campaign on exceed
        """
        # Calculate period if not provided
        if not period_start:
            if budget_type == "monthly":
                period_start = datetime.utcnow().replace(day=1).date()
            elif budget_type == "daily":
                period_start = datetime.utcnow().date()
            else:
                period_start = datetime.utcnow().date()

        if not period_end:
            if budget_type == "monthly":
                # Last day of month
                next_month = period_start.replace(day=28) + timedelta(days=4)
                period_end = next_month - timedelta(days=next_month.day)
            elif budget_type == "daily":
                period_end = period_start
            else:
                # Default to 30 days for campaign budgets
                period_end = period_start + timedelta(days=30)

        budget = Budget(
            tenant_id=tenant_id,
            campaign_id=campaign_id,
            name=name,
            budget_type=budget_type,
            budget_amount=budget_amount,
            currency=currency,
            period_start=period_start,
            period_end=period_end,
            alert_threshold_50=alert_50,
            alert_threshold_80=alert_80,
            alert_threshold_100=alert_100,
            auto_pause_on_exceed=auto_pause,
            is_active=True,
        )

        self.session.add(budget)
        await self.session.flush()

        logger.info(f"Created budget: {name} ({budget_amount} {currency})")

        return budget

    async def get_budget(self, budget_id: UUID) -> Optional[Budget]:
        """Get budget by ID"""
        return await self.session.get(Budget, budget_id)

    async def get_tenant_budgets(
        self,
        tenant_id: UUID,
        active_only: bool = True,
    ) -> List[Budget]:
        """Get all budgets for a tenant"""
        query = select(Budget).where(Budget.tenant_id == tenant_id)

        if active_only:
            query = query.where(Budget.is_active == True)

        query = query.order_by(Budget.created_at.desc())

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def get_budget_status(self, budget_id: UUID) -> dict:
        """Get detailed budget status"""
        budget = await self.get_budget(budget_id)

        if not budget:
            raise ValueError(f"Budget not found: {budget_id}")

        # Calculate actual spend from cost events
        actual_spend = await self.session.scalar(
            select(func.sum(CostEvent.total_cost))
            .where(
                CostEvent.tenant_id == budget.tenant_id,
                CostEvent.timestamp >= datetime.combine(budget.period_start, datetime.min.time()),
                CostEvent.timestamp <= datetime.combine(budget.period_end, datetime.max.time()),
            )
        ) or Decimal("0")

        # Campaign filter if applicable
        if budget.campaign_id:
            actual_spend = await self.session.scalar(
                select(func.sum(CostEvent.total_cost))
                .where(
                    CostEvent.campaign_id == budget.campaign_id,
                    CostEvent.timestamp >= datetime.combine(budget.period_start, datetime.min.time()),
                    CostEvent.timestamp <= datetime.combine(budget.period_end, datetime.max.time()),
                )
            ) or Decimal("0")

        percent_used = (
            float(actual_spend / budget.budget_amount * 100)
            if budget.budget_amount else 0
        )

        remaining = budget.budget_amount - actual_spend

        # Days remaining
        today = datetime.utcnow().date()
        days_remaining = max(0, (budget.period_end - today).days)

        # Daily burn rate
        days_elapsed = max(1, (today - budget.period_start).days)
        daily_burn = actual_spend / days_elapsed if days_elapsed > 0 else Decimal("0")

        # Projected end spend
        total_days = (budget.period_end - budget.period_start).days + 1
        projected_spend = daily_burn * total_days

        return {
            "budget_id": str(budget.id),
            "name": budget.name,
            "budget_type": budget.budget_type,
            "budget_amount": float(budget.budget_amount),
            "currency": budget.currency,
            "actual_spend": float(actual_spend),
            "percent_used": round(percent_used, 1),
            "remaining": float(remaining),
            "period_start": budget.period_start.isoformat(),
            "period_end": budget.period_end.isoformat(),
            "days_remaining": days_remaining,
            "daily_burn_rate": float(daily_burn),
            "projected_spend": float(projected_spend),
            "on_track": projected_spend <= budget.budget_amount,
            "is_active": budget.is_active,
        }

    async def update_budget(
        self,
        budget_id: UUID,
        **updates,
    ) -> Budget:
        """Update budget settings"""
        budget = await self.get_budget(budget_id)

        if not budget:
            raise ValueError(f"Budget not found: {budget_id}")

        allowed_fields = {
            "name", "budget_amount", "alert_threshold_50",
            "alert_threshold_80", "alert_threshold_100",
            "auto_pause_on_exceed", "is_active",
        }

        for field, value in updates.items():
            if field in allowed_fields:
                setattr(budget, field, value)

        budget.updated_at = datetime.utcnow()
        await self.session.flush()

        return budget

    async def deactivate_budget(self, budget_id: UUID) -> None:
        """Deactivate a budget"""
        budget = await self.get_budget(budget_id)
        if budget:
            budget.is_active = False
            budget.updated_at = datetime.utcnow()

    async def get_alerts(
        self,
        tenant_id: UUID,
        unacknowledged_only: bool = False,
        limit: int = 50,
    ) -> List[CostAlert]:
        """Get cost alerts for a tenant"""
        query = select(CostAlert).where(CostAlert.tenant_id == tenant_id)

        if unacknowledged_only:
            query = query.where(CostAlert.acknowledged == False)

        query = query.order_by(CostAlert.created_at.desc()).limit(limit)

        result = await self.session.execute(query)
        return list(result.scalars().all())

    async def acknowledge_alert(
        self,
        alert_id: UUID,
        acknowledged_by: str,
    ) -> None:
        """Acknowledge a cost alert"""
        alert = await self.session.get(CostAlert, alert_id)

        if alert:
            alert.acknowledged = True
            alert.acknowledged_at = datetime.utcnow()
            alert.acknowledged_by = acknowledged_by

    async def create_monthly_budgets(self, tenant_id: UUID) -> None:
        """
        Create next month's budgets based on current month.

        Called by scheduler at end of month.
        """
        today = datetime.utcnow().date()
        current_month_start = today.replace(day=1)

        # Get current monthly budgets
        result = await self.session.execute(
            select(Budget).where(
                Budget.tenant_id == tenant_id,
                Budget.budget_type == "monthly",
                Budget.period_start == current_month_start,
                Budget.is_active == True,
            )
        )
        current_budgets = result.scalars().all()

        # Calculate next month
        if today.month == 12:
            next_month_start = today.replace(year=today.year + 1, month=1, day=1)
        else:
            next_month_start = today.replace(month=today.month + 1, day=1)

        # Create next month budgets
        for budget in current_budgets:
            # Calculate next month end
            if next_month_start.month == 12:
                next_month_end = next_month_start.replace(day=31)
            else:
                next_next = next_month_start.replace(month=next_month_start.month + 1)
                next_month_end = next_next - timedelta(days=1)

            new_budget = Budget(
                tenant_id=tenant_id,
                campaign_id=budget.campaign_id,
                name=budget.name,
                budget_type="monthly",
                budget_amount=budget.budget_amount,
                currency=budget.currency,
                period_start=next_month_start,
                period_end=next_month_end,
                alert_threshold_50=budget.alert_threshold_50,
                alert_threshold_80=budget.alert_threshold_80,
                alert_threshold_100=budget.alert_threshold_100,
                auto_pause_on_exceed=budget.auto_pause_on_exceed,
                is_active=True,
            )
            self.session.add(new_budget)

        logger.info(f"Created {len(current_budgets)} monthly budgets for next month")
