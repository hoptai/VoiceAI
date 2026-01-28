"""Report generation service"""
import logging
from datetime import datetime, date, timedelta
from decimal import Decimal
from typing import Dict, List, Optional, Any
from uuid import UUID

from sqlalchemy import select, func, and_
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import CostEvent, DailySummary, Budget

logger = logging.getLogger(__name__)


class ReportGenerator:
    """
    Generate cost and usage reports.

    Provides various report formats for cost analysis.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def generate_daily_summary(
        self,
        tenant_id: UUID,
        report_date: date,
    ) -> DailySummary:
        """
        Generate or update daily summary for a tenant.

        Called daily by scheduler to aggregate costs.
        """
        start_time = datetime.combine(report_date, datetime.min.time())
        end_time = datetime.combine(report_date, datetime.max.time())

        # Check if summary exists
        result = await self.session.execute(
            select(DailySummary).where(
                DailySummary.tenant_id == tenant_id,
                DailySummary.date == report_date,
            )
        )
        summary = result.scalar_one_or_none()

        if not summary:
            summary = DailySummary(
                tenant_id=tenant_id,
                date=report_date,
            )
            self.session.add(summary)

        # Aggregate costs by service type
        cost_result = await self.session.execute(
            select(
                CostEvent.service_type,
                func.sum(CostEvent.total_cost).label("total"),
            )
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
            )
            .group_by(CostEvent.service_type)
        )

        costs = {row[0]: row[1] for row in cost_result.all()}

        summary.telephony_cost = costs.get("telephony", Decimal("0"))
        summary.stt_cost = costs.get("stt", Decimal("0"))
        summary.tts_cost = costs.get("tts", Decimal("0"))
        summary.llm_cost = costs.get("llm", Decimal("0"))
        summary.v2v_cost = costs.get("v2v", Decimal("0"))
        summary.infra_cost = costs.get("infra", Decimal("0"))
        summary.total_cost = sum(costs.values(), Decimal("0"))

        # Get call counts
        call_minutes = await self.session.scalar(
            select(func.sum(CostEvent.usage_quantity))
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
                CostEvent.service_type == "telephony",
            )
        ) or Decimal("0")

        summary.total_call_minutes = int(call_minutes)

        # Unique calls count
        call_count = await self.session.scalar(
            select(func.count(func.distinct(CostEvent.call_id)))
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
                CostEvent.call_id.isnot(None),
            )
        ) or 0

        summary.total_calls = call_count

        # Token count
        token_count = await self.session.scalar(
            select(func.sum(CostEvent.usage_quantity * 1000))  # Convert back from 1K units
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
                CostEvent.service_type == "llm",
            )
        ) or 0

        summary.total_tokens = int(token_count)

        # Efficiency metrics
        if summary.total_calls > 0:
            summary.cost_per_call = summary.total_cost / summary.total_calls
        if summary.total_call_minutes > 0:
            summary.cost_per_minute = summary.total_cost / summary.total_call_minutes

        await self.session.flush()

        return summary

    async def get_cost_breakdown(
        self,
        tenant_id: UUID,
        start_date: date,
        end_date: date,
        group_by: str = "service",  # service, provider, campaign, day
    ) -> List[Dict[str, Any]]:
        """
        Get detailed cost breakdown.

        Args:
            tenant_id: Tenant identifier
            start_date: Report start date
            end_date: Report end date
            group_by: Grouping dimension
        """
        start_time = datetime.combine(start_date, datetime.min.time())
        end_time = datetime.combine(end_date, datetime.max.time())

        base_filters = [
            CostEvent.tenant_id == tenant_id,
            CostEvent.timestamp >= start_time,
            CostEvent.timestamp <= end_time,
        ]

        if group_by == "service":
            result = await self.session.execute(
                select(
                    CostEvent.service_type,
                    func.sum(CostEvent.total_cost).label("total_cost"),
                    func.sum(CostEvent.usage_quantity).label("total_usage"),
                    CostEvent.usage_unit,
                )
                .where(and_(*base_filters))
                .group_by(CostEvent.service_type, CostEvent.usage_unit)
                .order_by(func.sum(CostEvent.total_cost).desc())
            )

            return [
                {
                    "dimension": row[0],
                    "total_cost": float(row[1]),
                    "total_usage": float(row[2]),
                    "usage_unit": row[3],
                }
                for row in result.all()
            ]

        elif group_by == "provider":
            result = await self.session.execute(
                select(
                    CostEvent.provider,
                    CostEvent.service_type,
                    func.sum(CostEvent.total_cost).label("total_cost"),
                )
                .where(and_(*base_filters))
                .group_by(CostEvent.provider, CostEvent.service_type)
                .order_by(func.sum(CostEvent.total_cost).desc())
            )

            return [
                {
                    "provider": row[0],
                    "service_type": row[1],
                    "total_cost": float(row[2]),
                }
                for row in result.all()
            ]

        elif group_by == "campaign":
            result = await self.session.execute(
                select(
                    CostEvent.campaign_id,
                    func.sum(CostEvent.total_cost).label("total_cost"),
                    func.count(func.distinct(CostEvent.call_id)).label("call_count"),
                )
                .where(and_(*base_filters))
                .group_by(CostEvent.campaign_id)
                .order_by(func.sum(CostEvent.total_cost).desc())
            )

            return [
                {
                    "campaign_id": str(row[0]) if row[0] else None,
                    "total_cost": float(row[1]),
                    "call_count": row[2],
                }
                for row in result.all()
            ]

        elif group_by == "day":
            result = await self.session.execute(
                select(
                    func.date(CostEvent.timestamp).label("date"),
                    func.sum(CostEvent.total_cost).label("total_cost"),
                    func.count(func.distinct(CostEvent.call_id)).label("call_count"),
                )
                .where(and_(*base_filters))
                .group_by(func.date(CostEvent.timestamp))
                .order_by(func.date(CostEvent.timestamp))
            )

            return [
                {
                    "date": str(row[0]),
                    "total_cost": float(row[1]),
                    "call_count": row[2],
                }
                for row in result.all()
            ]

        return []

    async def get_cost_forecast(
        self,
        tenant_id: UUID,
        forecast_days: int = 30,
    ) -> Dict[str, Any]:
        """
        Forecast costs for the next N days.

        Uses simple linear projection based on recent trends.
        """
        # Get last 30 days of data
        end_date = datetime.utcnow().date()
        start_date = end_date - timedelta(days=30)

        # Get daily totals
        result = await self.session.execute(
            select(
                func.date(CostEvent.timestamp).label("date"),
                func.sum(CostEvent.total_cost).label("daily_cost"),
            )
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= datetime.combine(start_date, datetime.min.time()),
                CostEvent.timestamp <= datetime.combine(end_date, datetime.max.time()),
            )
            .group_by(func.date(CostEvent.timestamp))
            .order_by(func.date(CostEvent.timestamp))
        )

        daily_costs = [(row[0], float(row[1])) for row in result.all()]

        if not daily_costs:
            return {
                "forecast_days": forecast_days,
                "projected_cost": 0,
                "daily_average": 0,
                "confidence": "low",
                "trend": "unknown",
            }

        # Calculate average
        total_cost = sum(c[1] for c in daily_costs)
        days_with_data = len(daily_costs)
        daily_average = total_cost / days_with_data

        # Simple trend detection (compare first half vs second half)
        if days_with_data >= 14:
            mid = days_with_data // 2
            first_half_avg = sum(c[1] for c in daily_costs[:mid]) / mid
            second_half_avg = sum(c[1] for c in daily_costs[mid:]) / (days_with_data - mid)

            if second_half_avg > first_half_avg * 1.1:
                trend = "increasing"
                # Adjust projection upward
                growth_rate = (second_half_avg - first_half_avg) / first_half_avg
                projected_daily = daily_average * (1 + growth_rate)
            elif second_half_avg < first_half_avg * 0.9:
                trend = "decreasing"
                decline_rate = (first_half_avg - second_half_avg) / first_half_avg
                projected_daily = daily_average * (1 - decline_rate)
            else:
                trend = "stable"
                projected_daily = daily_average
        else:
            trend = "unknown"
            projected_daily = daily_average

        projected_cost = projected_daily * forecast_days

        # Confidence based on data availability
        if days_with_data >= 25:
            confidence = "high"
        elif days_with_data >= 14:
            confidence = "medium"
        else:
            confidence = "low"

        return {
            "forecast_days": forecast_days,
            "projected_cost": round(projected_cost, 2),
            "daily_average": round(daily_average, 2),
            "projected_daily": round(projected_daily, 2),
            "confidence": confidence,
            "trend": trend,
            "data_days": days_with_data,
        }

    async def calculate_roi(
        self,
        tenant_id: UUID,
        start_date: date,
        end_date: date,
        human_cost_per_hour: Decimal = Decimal("150"),  # INR
    ) -> Dict[str, Any]:
        """
        Calculate ROI metrics.

        Compares AI agent costs to human agent equivalent.
        """
        start_time = datetime.combine(start_date, datetime.min.time())
        end_time = datetime.combine(end_date, datetime.max.time())

        # Total AI costs
        total_cost = await self.session.scalar(
            select(func.sum(CostEvent.total_cost))
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
            )
        ) or Decimal("0")

        # Total call minutes
        call_minutes = await self.session.scalar(
            select(func.sum(CostEvent.usage_quantity))
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
                CostEvent.service_type == "telephony",
            )
        ) or Decimal("0")

        # Total calls
        call_count = await self.session.scalar(
            select(func.count(func.distinct(CostEvent.call_id)))
            .where(
                CostEvent.tenant_id == tenant_id,
                CostEvent.timestamp >= start_time,
                CostEvent.timestamp <= end_time,
                CostEvent.call_id.isnot(None),
            )
        ) or 0

        # Calculate human equivalent
        # Assume: 1 AI minute = 1.3 human minutes (context switching overhead)
        human_minutes = call_minutes * Decimal("1.3")
        human_hours = human_minutes / 60
        human_cost = human_hours * human_cost_per_hour

        # Savings
        savings = human_cost - total_cost
        roi_percent = (
            float((savings / human_cost) * 100)
            if human_cost > 0 else 0
        )

        return {
            "period": {
                "start": start_date.isoformat(),
                "end": end_date.isoformat(),
            },
            "ai_costs": {
                "total": float(total_cost),
                "per_call": float(total_cost / call_count) if call_count else 0,
                "per_minute": float(total_cost / call_minutes) if call_minutes else 0,
            },
            "human_equivalent": {
                "hours": float(human_hours),
                "cost": float(human_cost),
                "cost_per_hour": float(human_cost_per_hour),
            },
            "comparison": {
                "savings": float(savings),
                "roi_percent": round(roi_percent, 1),
                "efficiency_factor": 1.3,
            },
            "volume": {
                "total_calls": call_count,
                "total_minutes": float(call_minutes),
            },
        }

    async def get_optimization_recommendations(
        self,
        tenant_id: UUID,
    ) -> List[Dict[str, Any]]:
        """
        Generate cost optimization recommendations.

        Analyzes usage patterns and suggests improvements.
        """
        recommendations = []

        # Analyze last 30 days
        end_date = datetime.utcnow().date()
        start_date = end_date - timedelta(days=30)
        start_time = datetime.combine(start_date, datetime.min.time())
        end_time = datetime.combine(end_date, datetime.max.time())

        base_filters = [
            CostEvent.tenant_id == tenant_id,
            CostEvent.timestamp >= start_time,
            CostEvent.timestamp <= end_time,
        ]

        # Check provider distribution
        provider_costs = await self.session.execute(
            select(
                CostEvent.service_type,
                CostEvent.provider,
                func.sum(CostEvent.total_cost).label("total"),
            )
            .where(and_(*base_filters))
            .group_by(CostEvent.service_type, CostEvent.provider)
        )

        provider_data = {}
        for row in provider_costs.all():
            if row[0] not in provider_data:
                provider_data[row[0]] = {}
            provider_data[row[0]][row[1]] = float(row[2])

        # Check for cheaper alternatives
        if "stt" in provider_data:
            if provider_data["stt"].get("openai", 0) > 0:
                recommendations.append({
                    "category": "provider",
                    "priority": "medium",
                    "title": "Consider Deepgram for STT",
                    "description": "Deepgram Nova-2 is approximately 30% cheaper than Whisper API with similar quality.",
                    "potential_savings": provider_data["stt"].get("openai", 0) * 0.3,
                })

        if "tts" in provider_data:
            if provider_data["tts"].get("elevenlabs", 0) > 100:
                recommendations.append({
                    "category": "provider",
                    "priority": "low",
                    "title": "Use Sarvam TTS for Hindi content",
                    "description": "For Hindi/Hinglish calls, Sarvam TTS is 60% cheaper and provides native pronunciation.",
                    "potential_savings": provider_data["tts"].get("elevenlabs", 0) * 0.2,
                })

        # Check LLM usage patterns
        llm_cost = sum(provider_data.get("llm", {}).values())
        if llm_cost > 0:
            # Check if using expensive model for simple tasks
            recommendations.append({
                "category": "efficiency",
                "priority": "high",
                "title": "Use GPT-4o-mini for intent classification",
                "description": "Simple intents can be classified with GPT-4o-mini at 10x lower cost.",
                "potential_savings": llm_cost * 0.15,
            })

        # Check call patterns
        call_minutes = await self.session.scalar(
            select(func.sum(CostEvent.usage_quantity))
            .where(
                *base_filters,
                CostEvent.service_type == "telephony",
            )
        ) or 0

        if call_minutes > 1000:
            recommendations.append({
                "category": "negotiation",
                "priority": "medium",
                "title": "Negotiate volume discounts",
                "description": f"With {int(call_minutes)} minutes/month, consider negotiating volume rates with telephony providers.",
                "potential_savings": float(call_minutes) * 0.002,
            })

        return sorted(recommendations, key=lambda x: -x.get("potential_savings", 0))
