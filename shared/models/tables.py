"""SQLAlchemy table models for VoiceAI Platform"""
import uuid
from datetime import date, datetime, time
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    Time,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func

from .database import Base
from .enums import CallOutcome, CallStatus, CampaignStatus, EscalationReason, ServiceType


# ============================================================================
# Campaign Management Tables
# ============================================================================


class Campaign(Base):
    """Outbound calling campaign"""

    __tablename__ = "campaigns"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text)
    status: Mapped[CampaignStatus] = mapped_column(
        String(20), nullable=False, default=CampaignStatus.DRAFT
    )

    # Scheduling
    start_date: Mapped[date] = mapped_column(Date, nullable=False)
    end_date: Mapped[Optional[date]] = mapped_column(Date)
    call_window_start: Mapped[time] = mapped_column(Time, nullable=False, default=time(9, 0))
    call_window_end: Mapped[time] = mapped_column(Time, nullable=False, default=time(21, 0))
    timezone: Mapped[str] = mapped_column(String(50), nullable=False, default="Asia/Kolkata")

    # Retry configuration
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    retry_delay_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=60)

    # Conversation flow
    flow_config_id: Mapped[str] = mapped_column(
        String(100), nullable=False, default="motor_renewal"
    )
    language_preference: Mapped[str] = mapped_column(String(20), nullable=False, default="en-IN")

    # Tenant (for multi-tenancy)
    tenant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))

    # Metadata
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    contacts: Mapped[list["Contact"]] = relationship(back_populates="campaign", lazy="dynamic")
    calls: Mapped[list["Call"]] = relationship(back_populates="campaign", lazy="dynamic")

    __table_args__ = (
        CheckConstraint("call_window_start < call_window_end", name="valid_call_window"),
    )


class Contact(Base):
    """Contact to be called in a campaign"""

    __tablename__ = "contacts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False
    )

    # Encrypted PII fields
    phone_number_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    phone_number_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    name_encrypted: Mapped[Optional[bytes]] = mapped_column(LargeBinary)

    # Non-PII policy reference
    policy_reference_id: Mapped[str] = mapped_column(String(100), nullable=False)
    policy_expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    insurer_name: Mapped[Optional[str]] = mapped_column(String(100))
    vehicle_type: Mapped[Optional[str]] = mapped_column(String(50))

    # Call scheduling
    preferred_language: Mapped[Optional[str]] = mapped_column(String(20))
    do_not_call_before: Mapped[Optional[time]] = mapped_column(Time)
    do_not_call_after: Mapped[Optional[time]] = mapped_column(Time)

    # Status tracking
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    next_attempt_after: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    is_exhausted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    final_outcome: Mapped[Optional[CallOutcome]] = mapped_column(String(30))

    # Consent tracking
    consent_given: Mapped[Optional[bool]] = mapped_column(Boolean)
    consent_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    opt_out_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    opt_out_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    # Metadata
    external_id: Mapped[Optional[str]] = mapped_column(String(255))
    metadata: Mapped[Optional[dict]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    campaign: Mapped["Campaign"] = relationship(back_populates="contacts")
    calls: Mapped[list["Call"]] = relationship(back_populates="contact", lazy="dynamic")

    __table_args__ = (
        UniqueConstraint("campaign_id", "phone_number_hash", name="unique_phone_per_campaign"),
        Index("idx_contacts_campaign_pending", "campaign_id"),
        Index("idx_contacts_next_attempt", "next_attempt_after"),
    )


class Call(Base):
    """Individual call attempt"""

    __tablename__ = "calls"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    contact_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("contacts.id", ondelete="CASCADE"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False
    )

    # Attempt tracking
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)

    # Telephony details
    telephony_provider: Mapped[str] = mapped_column(String(50), nullable=False)
    telephony_call_sid: Mapped[Optional[str]] = mapped_column(String(255))
    telephony_status: Mapped[Optional[str]] = mapped_column(String(50))

    # Call lifecycle
    status: Mapped[CallStatus] = mapped_column(
        String(20), nullable=False, default=CallStatus.PENDING
    )
    outcome: Mapped[Optional[CallOutcome]] = mapped_column(String(30))

    # Timing
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    initiated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_seconds: Mapped[Optional[int]] = mapped_column(Integer)

    # State machine tracking
    final_state: Mapped[Optional[str]] = mapped_column(String(100))
    state_history: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)

    # Escalation
    was_escalated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    escalation_reason: Mapped[Optional[EscalationReason]] = mapped_column(String(50))
    escalation_timestamp: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    escalated_to: Mapped[Optional[str]] = mapped_column(String(255))

    # Quality metrics
    avg_confidence_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3))
    min_confidence_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3))
    guardrail_triggers: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Audit references
    recording_url: Mapped[Optional[str]] = mapped_column(Text)
    transcript_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))

    # Error tracking
    error_code: Mapped[Optional[str]] = mapped_column(String(50))
    error_message: Mapped[Optional[str]] = mapped_column(Text)

    # Timestamps
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # Relationships
    contact: Mapped["Contact"] = relationship(back_populates="calls")
    campaign: Mapped["Campaign"] = relationship(back_populates="calls")
    transcript: Mapped[Optional["CallTranscript"]] = relationship(back_populates="call")
    events: Mapped[list["CallEvent"]] = relationship(back_populates="call", lazy="dynamic")

    __table_args__ = (
        Index("idx_calls_status", "status"),
        Index("idx_calls_campaign_date", "campaign_id", "initiated_at"),
    )


class CallTranscript(Base):
    """Full transcript of a call"""

    __tablename__ = "call_transcripts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False
    )

    # Encrypted transcript
    transcript_encrypted: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)

    # Metadata
    language_detected: Mapped[Optional[str]] = mapped_column(String(20))
    word_count: Mapped[Optional[int]] = mapped_column(Integer)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    call: Mapped["Call"] = relationship(back_populates="transcript")


class CallEvent(Base):
    """Timestamped events during a call"""

    __tablename__ = "call_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    call_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("calls.id", ondelete="CASCADE"), nullable=False
    )

    # Event details
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)
    event_timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # State machine context
    from_state: Mapped[Optional[str]] = mapped_column(String(100))
    to_state: Mapped[Optional[str]] = mapped_column(String(100))

    # Intent context
    detected_intent: Mapped[Optional[str]] = mapped_column(String(100))
    intent_confidence: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3))

    # Content (sanitized - no raw PII)
    content_sanitized: Mapped[Optional[str]] = mapped_column(Text)

    # Guardrail context
    guardrail_name: Mapped[Optional[str]] = mapped_column(String(100))
    guardrail_action: Mapped[Optional[str]] = mapped_column(String(50))

    # Performance
    latency_ms: Mapped[Optional[int]] = mapped_column(Integer)

    metadata: Mapped[Optional[dict]] = mapped_column(JSONB)

    # Relationships
    call: Mapped["Call"] = relationship(back_populates="events")

    __table_args__ = (
        Index("idx_call_events_call_id", "call_id"),
        Index("idx_call_events_timestamp", "event_timestamp"),
    )


# ============================================================================
# Guardrails Tables
# ============================================================================


class ApprovedResponse(Base):
    """Pre-approved response templates"""

    __tablename__ = "approved_responses"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    # Response identification
    response_key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    category: Mapped[str] = mapped_column(String(50), nullable=False)

    # Multi-language support
    response_text_en: Mapped[str] = mapped_column(Text, nullable=False)
    response_text_hi: Mapped[Optional[str]] = mapped_column(Text)
    response_text_hinglish: Mapped[Optional[str]] = mapped_column(Text)

    # Usage context
    state_context: Mapped[Optional[list]] = mapped_column(ARRAY(String(100)))
    intent_context: Mapped[Optional[list]] = mapped_column(ARRAY(String(100)))

    # Metadata
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BlockedTopic(Base):
    """Topics that should trigger guardrails"""

    __tablename__ = "blocked_topics"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )

    topic_name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    description: Mapped[Optional[str]] = mapped_column(Text)

    # Detection patterns
    keywords: Mapped[list] = mapped_column(ARRAY(Text), nullable=False)
    regex_patterns: Mapped[Optional[list]] = mapped_column(ARRAY(Text))

    # Action on detection
    block_action: Mapped[str] = mapped_column(String(50), nullable=False, default="redirect")
    redirect_response_key: Mapped[Optional[str]] = mapped_column(
        String(100), ForeignKey("approved_responses.response_key")
    )

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# ============================================================================
# Analytics Tables
# ============================================================================


class AnalyticsDaily(Base):
    """Daily analytics aggregates"""

    __tablename__ = "analytics_daily"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="CASCADE"), nullable=False
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)

    # Call metrics
    calls_attempted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    calls_connected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    calls_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Outcome breakdown
    outcome_interested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_callback: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_not_interested: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_already_renewed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_wrong_number: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_escalated: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_language_issue: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    outcome_aborted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Quality metrics
    avg_call_duration_seconds: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))
    avg_confidence_score: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3))
    escalation_rate: Mapped[Optional[Decimal]] = mapped_column(Numeric(4, 3))

    # Cost tracking
    total_call_minutes: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))
    estimated_cost_inr: Mapped[Optional[Decimal]] = mapped_column(Numeric(10, 2))

    # Comparison metrics
    human_equivalent_hours: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 2))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (UniqueConstraint("campaign_id", "date", name="unique_campaign_date"),)


# ============================================================================
# FinOps Tables
# ============================================================================


class FinOpsCostEvent(Base):
    """Granular cost event tracking"""

    __tablename__ = "finops_cost_events"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    campaign_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    call_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))

    # Cost details
    service_type: Mapped[ServiceType] = mapped_column(String(50), nullable=False)
    provider: Mapped[str] = mapped_column(String(50), nullable=False)
    resource_id: Mapped[Optional[str]] = mapped_column(String(255))

    # Usage
    usage_quantity: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    usage_unit: Mapped[str] = mapped_column(String(20), nullable=False)

    # Cost
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="USD")

    # Tags
    tags: Mapped[Optional[dict]] = mapped_column(JSONB)

    __table_args__ = (
        Index("idx_finops_cost_tenant", "tenant_id"),
        Index("idx_finops_cost_timestamp", "timestamp"),
    )


class FinOpsBudget(Base):
    """Budget tracking"""

    __tablename__ = "finops_budgets"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    campaign_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))

    budget_type: Mapped[str] = mapped_column(String(20), nullable=False)
    budget_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), default="INR")

    # Alerts
    alert_threshold_50: Mapped[bool] = mapped_column(Boolean, default=True)
    alert_threshold_80: Mapped[bool] = mapped_column(Boolean, default=True)
    alert_threshold_100: Mapped[bool] = mapped_column(Boolean, default=True)
    auto_pause_on_exceed: Mapped[bool] = mapped_column(Boolean, default=False)

    # Current period
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    spent_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FinOpsDailySummary(Base):
    """Daily cost aggregates"""

    __tablename__ = "finops_daily_summary"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    date: Mapped[date] = mapped_column(Date, nullable=False)
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)

    # Totals by service
    telephony_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    stt_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    tts_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    llm_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    v2v_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    infra_cost: Mapped[Decimal] = mapped_column(Numeric(10, 2), default=0)
    total_cost: Mapped[Decimal] = mapped_column(Numeric(12, 2), default=0)

    # Usage metrics
    total_call_minutes: Mapped[int] = mapped_column(Integer, default=0)
    total_calls: Mapped[int] = mapped_column(Integer, default=0)

    # Efficiency
    cost_per_call: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 4))
    cost_per_minute: Mapped[Optional[Decimal]] = mapped_column(Numeric(8, 4))

    __table_args__ = (UniqueConstraint("date", "tenant_id", name="unique_date_tenant"),)


# ============================================================================
# Knowledge Platform Tables
# ============================================================================


class KnowledgeDomain(Base):
    """Knowledge domain hierarchy"""

    __tablename__ = "knowledge_domains"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    tenant_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True))
    is_core: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_domain_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_domains.id")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    documents: Mapped[list["KnowledgeDocument"]] = relationship(back_populates="domain")


class KnowledgeDocument(Base):
    """Knowledge document"""

    __tablename__ = "knowledge_documents"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    domain_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_domains.id"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_url: Mapped[Optional[str]] = mapped_column(Text)
    title: Mapped[Optional[str]] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    parent_document_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_documents.id")
    )
    metadata: Mapped[Optional[dict]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    # Relationships
    domain: Mapped["KnowledgeDomain"] = relationship(back_populates="documents")
    chunks: Mapped[list["KnowledgeChunk"]] = relationship(back_populates="document")


class KnowledgeChunk(Base):
    """Knowledge chunk with embedding reference"""

    __tablename__ = "knowledge_chunks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_documents.id", ondelete="CASCADE"), nullable=False
    )
    parent_chunk_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("knowledge_chunks.id")
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_id: Mapped[str] = mapped_column(String(100), nullable=False)
    chunk_type: Mapped[str] = mapped_column(String(50), nullable=False)
    metadata: Mapped[Optional[dict]] = mapped_column(JSONB)

    # Relationships
    document: Mapped["KnowledgeDocument"] = relationship(back_populates="chunks")
