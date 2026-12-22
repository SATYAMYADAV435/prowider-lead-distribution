from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Service(Base):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)


class Provider(Base):
    __tablename__ = "providers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    monthly_quota: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    # Leads consumed in the current subscription cycle. Incremented inside
    # the allocation transaction while the provider row is locked, and reset
    # to 0 only by a verified successful payment webhook.
    quota_used: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    subscription_status: Mapped[str] = mapped_column(
        String(30), default="inactive", nullable=False
    )  # inactive | pending_payment | active

    services: Mapped[list["ProviderService"]] = relationship(back_populates="provider")

    @property
    def remaining_quota(self) -> int:
        return max(0, self.monthly_quota - self.quota_used)


class ProviderService(Base):
    __tablename__ = "provider_services"

    provider_id: Mapped[int] = mapped_column(
        ForeignKey("providers.id", ondelete="CASCADE"), primary_key=True
    )
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), primary_key=True
    )

    provider: Mapped[Provider] = relationship(back_populates="services")
    service: Mapped[Service] = relationship()


class AllocationState(Base):
    """Persistent fair-rotation pointer, one row per service.

    rotation_index is the position in that service's non-mandatory pool
    where the next allocation search starts. It lives in the database, so
    fairness survives application restarts, and the row is locked
    (SELECT ... FOR UPDATE) during allocation to serialise concurrent
    allocations for the same service.
    """

    __tablename__ = "allocation_state"

    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="CASCADE"), primary_key=True
    )
    rotation_index: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class Lead(Base):
    __tablename__ = "leads"
    __table_args__ = (
        # Database-level duplicate rule: one enquiry per mobile per service.
        # The same mobile may still enquire about a different service.
        UniqueConstraint("mobile_number", "service_id", name="uq_lead_mobile_service"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_name: Mapped[str] = mapped_column(String(120), nullable=False)
    mobile_number: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id"), nullable=False, index=True
    )
    description: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(30), default="pending_allocation", nullable=False
    )  # allocated | pending_allocation
    pending_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    service: Mapped[Service] = relationship()
    assignments: Mapped[list["LeadAssignment"]] = relationship(
        back_populates="lead", cascade="all, delete-orphan"
    )


class LeadAssignment(Base):
    __tablename__ = "lead_assignments"
    __table_args__ = (
        UniqueConstraint("lead_id", "provider_id", name="uq_assignment_lead_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[int] = mapped_column(
        ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )

    lead: Mapped[Lead] = relationship(back_populates="assignments")
    provider: Mapped[Provider] = relationship()


class Notification(Base):
    """Simulated provider email notification for one assignment.

    A failed notification never rolls back the lead or its assignments;
    the failure is recorded here and can be retried without creating
    duplicate assignments (unique lead+provider+channel).
    """

    __tablename__ = "notifications"
    __table_args__ = (
        UniqueConstraint("lead_id", "provider_id", "channel", name="uq_notification"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider_id: Mapped[int] = mapped_column(
        ForeignKey("providers.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(20), default="email", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    provider_id: Mapped[int] = mapped_column(
        ForeignKey("providers.id", ondelete="CASCADE"), nullable=False, index=True
    )
    amount_paise: Mapped[int] = mapped_column(Integer, default=49900, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="pending", nullable=False
    )  # pending | success | failed
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class WebhookEvent(Base):
    """One row per processed gateway event_id — the idempotency record.

    The unique constraint on event_id means a duplicate webhook delivery
    can never apply its effect (quota reset) a second time.
    """

    __tablename__ = "webhook_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    payment_id: Mapped[int | None] = mapped_column(
        ForeignKey("payments.id", ondelete="SET NULL"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(60), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )


class PaymentEventLog(Base):
    """Append-only history of every webhook attempt, including duplicates
    and invalid signatures, so evaluators can audit what happened."""

    __tablename__ = "payment_event_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    payment_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    # processed_success | processed_failed | duplicate_rejected |
    # already_processed_payment | invalid_signature
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False
    )
