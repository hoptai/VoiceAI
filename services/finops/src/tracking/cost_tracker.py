"""Cost tracking service"""
import logging
from datetime import datetime
from decimal import Decimal
from typing import Optional, Dict, Any
from uuid import UUID

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import CostEvent, Budget, DailySummary, CostAlert
from .providers import get_cost_config, ProviderCostConfig

logger = logging.getLogger(__name__)


class CostTracker:
    """
    Central cost tracking service.

    Records all billable events and manages budget tracking.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def record_cost(
        self,
        tenant_id: UUID,
        service_type: str,
        provider: str,
        usage_quantity: Decimal,
        usage_unit: str,
        unit_cost: Decimal,
        currency: str = "USD",
        campaign_id: Optional[UUID] = None,
        call_id: Optional[UUID] = None,
        resource_id: Optional[str] = None,
        tags: Optional[Dict[str, Any]] = None,
    ) -> CostEvent:
        """
        Record a cost event.

        Args:
            tenant_id: Tenant identifier
            service_type: Type of service (telephony, stt, tts, llm, v2v, infra)
            provider: Service provider name
            usage_quantity: Amount used
            usage_unit: Unit of measurement
            unit_cost: Cost per unit
            currency: Currency code
            campaign_id: Optional campaign reference
            call_id: Optional call reference
            resource_id: Optional resource identifier
            tags: Optional tags for cost allocation

        Returns:
            Created CostEvent
        """
        total_cost = usage_quantity * unit_cost

        event = CostEvent(
            tenant_id=tenant_id,
            campaign_id=campaign_id,
            call_id=call_id,
            service_type=service_type,
            provider=provider,
            resource_id=resource_id,
            usage_quantity=usage_quantity,
            usage_unit=usage_unit,
            unit_cost=unit_cost,
            total_cost=total_cost,
            currency=currency,
            tags=tags or {},
        )

        self.session.add(event)
        await self.session.flush()

        # Update budgets
        await self._update_budget_spend(tenant_id, campaign_id, total_cost, currency)

        logger.debug(
            f"Recorded cost: {service_type}/{provider} "
            f"{usage_quantity} {usage_unit} = {total_cost} {currency}"
        )

        return event

    async def record_telephony_cost(
        self,
        tenant_id: UUID,
        provider_key: str,
        duration_seconds: int,
        campaign_id: Optional[UUID] = None,
        call_id: Optional[UUID] = None,
    ) -> CostEvent:
        """Record telephony cost for a call"""
        config = get_cost_config(provider_key)
        minutes = Decimal(duration_seconds) / 60

        return await self.record_cost(
            tenant_id=tenant_id,
            service_type=config.service_type,
            provider=config.provider,
            usage_quantity=minutes,
            usage_unit=config.unit,
            unit_cost=config.cost_per_unit,
            currency=config.currency,
            campaign_id=campaign_id,
            call_id=call_id,
        )

    async def record_stt_cost(
        self,
        tenant_id: UUID,
        provider_key: str,
        audio_seconds: int,
        campaign_id: Optional[UUID] = None,
        call_id: Optional[UUID] = None,
    ) -> CostEvent:
        """Record STT cost for transcription"""
        config = get_cost_config(provider_key)
        minutes = Decimal(audio_seconds) / 60

        return await self.record_cost(
            tenant_id=tenant_id,
            service_type=config.service_type,
            provider=config.provider,
            usage_quantity=minutes,
            usage_unit=config.unit,
            unit_cost=config.cost_per_unit,
            currency=config.currency,
            campaign_id=campaign_id,
            call_id=call_id,
        )

    async def record_tts_cost(
        self,
        tenant_id: UUID,
        provider_key: str,
        character_count: int,
        campaign_id: Optional[UUID] = None,
        call_id: Optional[UUID] = None,
    ) -> CostEvent:
        """Record TTS cost for synthesis"""
        config = get_cost_config(provider_key)

        return await self.record_cost(
            tenant_id=tenant_id,
            service_type=config.service_type,
            provider=config.provider,
            usage_quantity=Decimal(character_count),
            usage_unit=config.unit,
            unit_cost=config.cost_per_unit,
            currency=config.currency,
            campaign_id=campaign_id,
            call_id=call_id,
        )

    async def record_llm_cost(
        self,
        tenant_id: UUID,
        provider_key: str,
        token_count: int,
        campaign_id: Optional[UUID] = None,
        call_id: Optional[UUID] = None,
    ) -> CostEvent:
        """Record LLM cost for inference"""
        config = get_cost_config(provider_key)
        # LLM costs are per 1K tokens
        units = Decimal(token_count) / 1000

        return await self.record_cost(
            tenant_id=tenant_id,
            service_type=config.service_type,
            provider=config.provider,
            usage_quantity=units,
            usage_unit=config.unit,
            unit_cost=config.cost_per_unit,
            currency=config.currency,
            campaign_id=campaign_id,
            call_id=call_id,
        )

    async def record_call_costs(
        self,
        tenant_id: UUID,
        call_id: UUID,
        campaign_id: Optional[UUID],
        telephony_provider: str,
        stt_provider: str,
        tts_provider: str,
        llm_provider: str,
        call_duration_seconds: int,
        input_tokens: int,
        output_tokens: int,
        tts_characters: int,
    ) -> Dict[str, CostEvent]:
        """
        Record all costs for a completed call.

        Convenience method to record telephony, STT, TTS, and LLM costs together.
        """
        events = {}

        # Telephony
        events["telephony"] = await self.record_telephony_cost(
            tenant_id=tenant_id,
            provider_key=telephony_provider,
            duration_seconds=call_duration_seconds,
            campaign_id=campaign_id,
            call_id=call_id,
        )

        # STT (same duration as call)
        events["stt"] = await self.record_stt_cost(
            tenant_id=tenant_id,
            provider_key=stt_provider,
            audio_seconds=call_duration_seconds,
            campaign_id=campaign_id,
            call_id=call_id,
        )

        # TTS
        events["tts"] = await self.record_tts_cost(
            tenant_id=tenant_id,
            provider_key=tts_provider,
            character_count=tts_characters,
            campaign_id=campaign_id,
            call_id=call_id,
        )

        # LLM input
        events["llm_input"] = await self.record_llm_cost(
            tenant_id=tenant_id,
            provider_key=f"{llm_provider}_input",
            token_count=input_tokens,
            campaign_id=campaign_id,
            call_id=call_id,
        )

        # LLM output
        events["llm_output"] = await self.record_llm_cost(
            tenant_id=tenant_id,
            provider_key=f"{llm_provider}_output",
            token_count=output_tokens,
            campaign_id=campaign_id,
            call_id=call_id,
        )

        return events

    async def _update_budget_spend(
        self,
        tenant_id: UUID,
        campaign_id: Optional[UUID],
        amount: Decimal,
        currency: str,
    ) -> None:
        """Update budget spend amounts and check thresholds"""
        today = datetime.utcnow().date()

        # Find applicable budgets
        budgets = await self.session.execute(
            select(Budget).where(
                Budget.tenant_id == tenant_id,
                Budget.is_active == True,
                Budget.period_start <= today,
                Budget.period_end >= today,
            )
        )

        for budget in budgets.scalars():
            # Skip campaign budgets if no campaign_id or mismatch
            if budget.campaign_id and budget.campaign_id != campaign_id:
                continue

            # Convert currency if needed (simplified - should use actual rates)
            converted_amount = amount
            if budget.currency != currency:
                if currency == "USD" and budget.currency == "INR":
                    converted_amount = amount * Decimal("83")  # Approximate
                elif currency == "INR" and budget.currency == "USD":
                    converted_amount = amount / Decimal("83")

            # Update spend
            budget.spent_amount = (budget.spent_amount or Decimal("0")) + converted_amount

            # Check thresholds
            await self._check_budget_thresholds(budget)

    async def _check_budget_thresholds(self, budget: Budget) -> None:
        """Check budget thresholds and create alerts if needed"""
        if not budget.budget_amount:
            return

        percent_used = (budget.spent_amount / budget.budget_amount) * 100

        # Determine which threshold was crossed
        threshold_crossed = None
        if percent_used >= 100 and budget.last_alert_sent != "100":
            threshold_crossed = "100"
        elif percent_used >= 80 and budget.last_alert_sent not in ("80", "100"):
            threshold_crossed = "80"
        elif percent_used >= 50 and budget.last_alert_sent not in ("50", "80", "100"):
            threshold_crossed = "50"

        if threshold_crossed:
            # Check if alert is enabled
            alert_enabled = {
                "50": budget.alert_threshold_50,
                "80": budget.alert_threshold_80,
                "100": budget.alert_threshold_100,
            }.get(threshold_crossed, False)

            if alert_enabled:
                alert = CostAlert(
                    budget_id=budget.id,
                    tenant_id=budget.tenant_id,
                    alert_type=f"threshold_{threshold_crossed}",
                    threshold_percent=int(threshold_crossed),
                    current_spend=budget.spent_amount,
                    budget_amount=budget.budget_amount,
                    message=f"Budget '{budget.name}' has reached {threshold_crossed}% "
                           f"({budget.spent_amount}/{budget.budget_amount} {budget.currency})",
                )
                self.session.add(alert)
                budget.last_alert_sent = threshold_crossed

                logger.warning(
                    f"Budget alert: {budget.name} at {threshold_crossed}% "
                    f"({budget.spent_amount}/{budget.budget_amount})"
                )

            # Auto-pause if configured and at 100%
            if threshold_crossed == "100" and budget.auto_pause_on_exceed:
                logger.warning(f"Budget {budget.name} exceeded - auto-pause triggered")
                # TODO: Trigger campaign pause via event

    async def get_tenant_spend(
        self,
        tenant_id: UUID,
        start_date: datetime,
        end_date: datetime,
    ) -> Dict[str, Decimal]:
        """Get total spend by service type for a tenant"""
        result = await self.session.execute(
            select(
                CostEvent.service_type,
                func.sum(CostEvent.total_cost).label("total"),
            )
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_date,
                CostEvent.timestamp <= end_date,
            )
            .group_by(CostEvent.service_type)
        )

        return {row[0]: row[1] for row in result.all()}

    async def get_call_cost(self, call_id: UUID) -> Decimal:
        """Get total cost for a specific call"""
        result = await self.session.scalar(
            select(func.sum(CostEvent.total_cost))
            .where(CostEvent.call_id == call_id)
        )
        return result or Decimal("0")
