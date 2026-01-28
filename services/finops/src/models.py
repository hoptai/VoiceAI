"""FinOps database models"""
from datetime import datetime, date
from decimal import Decimal
from typing import Optional
from uuid import UUID, uuid4

from sqlalchemy import (
    Column, String, DateTime, Date, Boolean, Integer,
    Numeric, ForeignKey, Index, UniqueConstraint, text
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID, JSONB
from sqlalchemy.orm import relationship

from shared.models.database import Base


class CostEvent(Base):
    """Granular cost tracking for every billable event"""
    __tablename__ = "finops_cost_events"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    timestamp = Column(DateTime(timezone=True), nullable=False, default=datetime.utcnow)
    tenant_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    campaign_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)
    call_id = Column(PGUUID(as_uuid=True), nullable=True, index=True)

    # Cost details
    service_type = Column(String(50), nullable=False)  # telephony, stt, tts, llm, v2v, infra
    provider = Column(String(50), nullable=False)  # twilio, deepgram, openai, gcp
    resource_id = Column(String(255), nullable=True)

    # Usage
    usage_quantity = Column(Numeric(12, 4), nullable=False)
    usage_unit = Column(String(20), nullable=False)  # minutes, tokens, characters, gb

    # Cost
    unit_cost = Column(Numeric(10, 6), nullable=False)
    total_cost = Column(Numeric(12, 4), nullable=False)
    currency = Column(String(3), default="USD")

    # Tags for cost allocation
    tags = Column(JSONB, default={})

    __table_args__ = (
        Index("idx_cost_events_tenant_time", "tenant_id", "timestamp"),
        Index("idx_cost_events_service", "service_type", "provider"),
    )


class Budget(Base):
    """Budget definitions and tracking"""
    __tablename__ = "finops_budgets"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    tenant_id = Column(PGUUID(as_uuid=True), nullable=False, index=True)
    campaign_id = Column(PGUUID(as_uuid=True), nullable=True)  # NULL for tenant-level

    name = Column(String(255), nullable=False)
    budget_type = Column(String(20), nullable=False)  # monthly, campaign, daily
    budget_amount = Column(Numeric(12, 2), nullable=False)
    currency = Column(String(3), default="INR")

    # Alerts
    alert_threshold_50 = Column(Boolean, default=True)
    alert_threshold_80 = Column(Boolean, default=True)
    alert_threshold_100 = Column(Boolean, default=True)
    auto_pause_on_exceed = Column(Boolean, default=False)

    # Current period
    period_start = Column(Date, nullable=False)
    period_end = Column(Date, nullable=False)
    spent_amount = Column(Numeric(12, 2), default=0)

    # Status
    is_active = Column(Boolean, default=True)
    last_alert_sent = Column(String(20), nullable=True)  # 50, 80, 100

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)
    updated_at = Column(DateTime(timezone=True), onupdate=datetime.utcnow)


class DailySummary(Base):
    """Daily aggregated cost summaries"""
    __tablename__ = "finops_daily_summary"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    date = Column(Date, nullable=False)
    tenant_id = Column(PGUUID(as_uuid=True), nullable=False)

    # Costs by service
    telephony_cost = Column(Numeric(10, 2), default=0)
    stt_cost = Column(Numeric(10, 2), default=0)
    tts_cost = Column(Numeric(10, 2), default=0)
    llm_cost = Column(Numeric(10, 2), default=0)
    v2v_cost = Column(Numeric(10, 2), default=0)
    infra_cost = Column(Numeric(10, 2), default=0)
    total_cost = Column(Numeric(12, 2), default=0)

    # Usage metrics
    total_call_minutes = Column(Integer, default=0)
    total_calls = Column(Integer, default=0)
    total_tokens = Column(Integer, default=0)

    # Efficiency metrics
    cost_per_call = Column(Numeric(8, 4), nullable=True)
    cost_per_minute = Column(Numeric(8, 4), nullable=True)

    __table_args__ = (
        UniqueConstraint("date", "tenant_id", name="uq_daily_summary_date_tenant"),
        Index("idx_daily_summary_tenant_date", "tenant_id", "date"),
    )


class GCPBillingRecord(Base):
    """GCP billing data import"""
    __tablename__ = "finops_gcp_billing"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    billing_account_id = Column(String(100), nullable=True)
    project_id = Column(String(100), nullable=True)
    service_description = Column(String(255), nullable=True)
    sku_description = Column(String(255), nullable=True)

    usage_start_time = Column(DateTime(timezone=True), nullable=True)
    usage_end_time = Column(DateTime(timezone=True), nullable=True)
    usage_amount = Column(Numeric(16, 6), nullable=True)
    usage_unit = Column(String(50), nullable=True)

    cost = Column(Numeric(12, 6), nullable=True)
    currency = Column(String(3), nullable=True)

    labels = Column(JSONB, default={})
    imported_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    __table_args__ = (
        Index("idx_gcp_billing_project", "project_id"),
        Index("idx_gcp_billing_time", "usage_start_time"),
    )


class CostAlert(Base):
    """Cost alert history"""
    __tablename__ = "finops_cost_alerts"

    id = Column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    budget_id = Column(PGUUID(as_uuid=True), ForeignKey("finops_budgets.id"), nullable=False)
    tenant_id = Column(PGUUID(as_uuid=True), nullable=False)

    alert_type = Column(String(20), nullable=False)  # threshold_50, threshold_80, threshold_100, anomaly
    threshold_percent = Column(Integer, nullable=True)
    current_spend = Column(Numeric(12, 2), nullable=False)
    budget_amount = Column(Numeric(12, 2), nullable=False)

    message = Column(String(1000), nullable=True)
    acknowledged = Column(Boolean, default=False)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    acknowledged_by = Column(String(255), nullable=True)

    created_at = Column(DateTime(timezone=True), default=datetime.utcnow)

    # Relationships
    budget = relationship("Budget")
