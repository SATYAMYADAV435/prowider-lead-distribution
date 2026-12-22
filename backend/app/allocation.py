"""Lead creation + automatic distribution.

Concurrency design (see README for the full explanation):
- One database transaction per lead: insert lead -> lock allocation state
  -> lock provider rows in id order -> decide -> insert assignments +
  notifications + increment quota counters -> commit. Either everything
  commits or nothing does (no partial allocations).
- Duplicate enquiries are stopped by the UNIQUE(mobile_number, service_id)
  constraint, including under simultaneous submissions.
- The per-service AllocationState row lock serialises rotation decisions
  for that service; provider row locks (always taken in ascending id
  order to avoid deadlocks) protect quota counters across services.
- Mandatory providers are never silently skipped: if a mandatory
  provider is inactive/quota-exhausted, or fewer than 3 eligible
  providers exist, the lead is stored as pending_allocation with a
  human-readable reason and zero assignments.
"""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import (
    AllocationState,
    Lead,
    LeadAssignment,
    Notification,
    Provider,
    ProviderService,
    Service,
)

# Mandatory providers and the fair-rotation pool, by provider number.
RULES: dict[str, dict[str, list[int]]] = {
    "Service 1": {"mandatory": [1], "pool": [2, 3, 4]},
    "Service 2": {"mandatory": [5], "pool": [6, 7, 8]},
    "Service 3": {"mandatory": [1, 4], "pool": [2, 3, 5, 6, 7, 8]},
}
PROVIDERS_PER_LEAD = 3
# Test/demo hook: a description containing this marker simulates a failing
# provider-email notification on the first attempt (retry then succeeds).
NOTIFY_FAIL_MARKER = "NOTIFY_FAIL"


class DuplicateLeadError(Exception):
    pass


def _provider_number(provider: Provider) -> int:
    return int(provider.name.rsplit(" ", 1)[1])


def _eligible(provider: Provider) -> bool:
    return provider.is_active and provider.quota_used < provider.monthly_quota


def _lock_providers(session: Session, numbers: list[int]) -> dict[int, Provider]:
    names = [f"Provider {n}" for n in sorted(numbers)]
    stmt = (
        select(Provider)
        .where(Provider.name.in_(names))
        .order_by(Provider.id)
        .with_for_update()
    )
    providers = session.execute(stmt).scalars().all()
    return {_provider_number(p): p for p in providers}


def allocate_lead(session: Session, lead: Lead) -> Lead:
    """Allocate an already-inserted lead inside the caller's transaction."""
    service = session.get(Service, lead.service_id)
    rules = RULES[service.name]
    mandatory_numbers = rules["mandatory"]
    pool_numbers = rules["pool"]
    needed_from_pool = PROVIDERS_PER_LEAD - len(mandatory_numbers)

    # Lock rotation state first, then provider rows in id order.
    state = session.execute(
        select(AllocationState)
        .where(AllocationState.service_id == service.id)
        .with_for_update()
    ).scalar_one()
    providers = _lock_providers(session, mandatory_numbers + pool_numbers)

    # Sanity: every candidate must actually offer this service.
    offering = {
        pid
        for (pid,) in session.execute(
            select(ProviderService.provider_id).where(
                ProviderService.service_id == service.id
            )
        ).all()
    }

    reasons: list[str] = []
    for number in mandatory_numbers:
        p = providers[number]
        if p.id not in offering:
            reasons.append(f"{p.name} does not offer {service.name}")
        elif not p.is_active:
            reasons.append(f"Mandatory {p.name} is inactive")
        elif p.quota_used >= p.monthly_quota:
            reasons.append(
                f"Mandatory {p.name} has exhausted the monthly quota "
                f"({p.monthly_quota})"
            )

    # Fair rotation: scan the pool starting at the persistent pointer,
    # wrapping once, collecting eligible providers in rotation order.
    start = state.rotation_index % len(pool_numbers)
    rotated = pool_numbers[start:] + pool_numbers[:start]
    chosen_pool: list[int] = []
    for number in rotated:
        if len(chosen_pool) >= needed_from_pool:
            break
        p = providers[number]
        if p.id in offering and _eligible(p):
            chosen_pool.append(number)

    if len(chosen_pool) < needed_from_pool:
        reasons.append(
            f"Only {len(chosen_pool)} eligible provider(s) available in the "
            f"rotation pool for {service.name}; {needed_from_pool} required "
            f"(others inactive or quota-exhausted)"
        )

    if reasons:
        lead.status = "pending_allocation"
        lead.pending_reason = "; ".join(reasons)
        return lead

    chosen = mandatory_numbers + chosen_pool
    assert len(chosen) == PROVIDERS_PER_LEAD
    assert len(set(chosen)) == PROVIDERS_PER_LEAD

    for number in chosen:
        provider = providers[number]
        session.add(LeadAssignment(lead_id=lead.id, provider_id=provider.id))
        provider.quota_used += 1  # atomic under the row lock
        simulate_failure = NOTIFY_FAIL_MARKER in (lead.description or "")
        session.add(
            Notification(
                lead_id=lead.id,
                provider_id=provider.id,
                channel="email",
                status="failed" if simulate_failure else "sent",
                attempts=1,
                last_error=(
                    "Simulated provider email delivery failure"
                    if simulate_failure
                    else None
                ),
            )
        )

    # Advance the persistent rotation pointer past the last pool pick so
    # the next lead starts after it (fair round-robin over time).
    last_pick_position = pool_numbers.index(chosen_pool[-1])
    state.rotation_index = (last_pick_position + 1) % len(pool_numbers)

    lead.status = "allocated"
    lead.pending_reason = None
    return lead


def create_lead(
    session: Session,
    *,
    customer_name: str,
    mobile_number: str,
    city: str,
    service_id: int,
    description: str,
) -> Lead:
    """Insert + allocate a lead in a single transaction."""
    lead = Lead(
        customer_name=customer_name.strip(),
        mobile_number=mobile_number.strip(),
        city=city.strip(),
        service_id=service_id,
        description=description.strip(),
        status="pending_allocation",
    )
    session.add(lead)
    try:
        session.flush()  # unique(mobile, service) enforced here
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateLeadError(
            "An enquiry with this mobile number already exists for this service."
        ) from exc
    allocate_lead(session, lead)
    session.commit()
    session.refresh(lead)
    return lead


def retry_pending_allocations(session: Session) -> dict:
    """Re-run allocation for every pending lead. Already-allocated leads
    are untouched, so retries never create duplicate assignments."""
    pending_ids = [
        lead_id
        for (lead_id,) in session.execute(
            select(Lead.id)
            .where(Lead.status == "pending_allocation")
            .order_by(Lead.id)
        ).all()
    ]
    allocated, still_pending = [], []
    for lead_id in pending_ids:
        lead = session.execute(
            select(Lead).where(Lead.id == lead_id).with_for_update()
        ).scalar_one()
        if lead.status != "pending_allocation":
            session.commit()
            continue
        allocate_lead(session, lead)
        session.commit()
        (allocated if lead.status == "allocated" else still_pending).append(lead.id)
    return {"allocated_lead_ids": allocated, "still_pending_lead_ids": still_pending}


def retry_failed_notifications(session: Session) -> dict:
    """Retry failed notifications. Assignments are never recreated."""
    failed = (
        session.execute(
            select(Notification)
            .where(Notification.status == "failed")
            .order_by(Notification.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    retried = []
    for notification in failed:
        notification.attempts += 1
        # Simulated transient failure: the retry succeeds.
        notification.status = "sent"
        notification.last_error = None
        retried.append(notification.id)
    session.commit()
    return {"retried_notification_ids": retried, "count": len(retried)}
