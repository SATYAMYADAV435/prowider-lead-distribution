import json
import re
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .allocation import (
    DuplicateLeadError,
    create_lead,
    retry_failed_notifications,
    retry_pending_allocations,
)
from .config import cors_origins, test_tools_token
from .db import SessionLocal, get_session, init_db
from .models import (
    Lead,
    LeadAssignment,
    Notification,
    Payment,
    PaymentEventLog,
    Provider,
    ProviderService,
    Service,
    WebhookEvent,
)
from .payments import SIGNATURE_HEADER, create_subscription, process_webhook, sign_payload

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(title="Prowider Lead Distribution API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------- schemas
class LeadCreate(BaseModel):
    customer_name: str = Field(min_length=2, max_length=120)
    mobile_number: str = Field(min_length=10, max_length=20)
    city: str = Field(min_length=2, max_length=120)
    service_id: int
    description: str = Field(min_length=5, max_length=2000)

    @field_validator("mobile_number")
    @classmethod
    def validate_mobile(cls, value: str) -> str:
        digits = re.sub(r"[\s\-()]", "", value.strip())
        if not re.fullmatch(r"\+?\d{10,15}", digits):
            raise ValueError("Enter a valid mobile number (10-15 digits)")
        return digits


class SubscribeCreate(BaseModel):
    provider_id: int
    amount_paise: int = Field(default=49900, gt=0)


class GenerateLeads(BaseModel):
    count: int = Field(default=1, ge=1, le=50)
    service_id: int | None = None


class SimulatePayment(BaseModel):
    provider_id: int
    outcome: str = Field(default="success", pattern="^(success|failed)$")
    duplicate: bool = False
    invalid_signature: bool = False


# ---------------------------------------------------------------- helpers
def provider_dict(session: Session, provider: Provider) -> dict:
    service_names = [
        name
        for (name,) in session.execute(
            select(Service.name)
            .join(ProviderService, ProviderService.service_id == Service.id)
            .where(ProviderService.provider_id == provider.id)
            .order_by(Service.id)
        ).all()
    ]
    total_received = session.execute(
        select(func.count(LeadAssignment.id)).where(
            LeadAssignment.provider_id == provider.id
        )
    ).scalar_one()
    return {
        "id": provider.id,
        "name": provider.name,
        "services": service_names,
        "monthly_quota": provider.monthly_quota,
        "quota_used": provider.quota_used,
        "remaining_quota": provider.remaining_quota,
        "total_leads_received": total_received,
        "is_active": provider.is_active,
        "subscription_status": provider.subscription_status,
    }


def lead_dict(session: Session, lead: Lead) -> dict:
    service = session.get(Service, lead.service_id)
    assigned = [
        name
        for (name,) in session.execute(
            select(Provider.name)
            .join(LeadAssignment, LeadAssignment.provider_id == Provider.id)
            .where(LeadAssignment.lead_id == lead.id)
            .order_by(Provider.id)
        ).all()
    ]
    return {
        "id": lead.id,
        "customer_name": lead.customer_name,
        "mobile_number": lead.mobile_number,
        "city": lead.city,
        "service_id": lead.service_id,
        "service_name": service.name if service else None,
        "description": lead.description,
        "status": lead.status,
        "pending_reason": lead.pending_reason,
        "assigned_providers": assigned,
        "created_at": lead.created_at.isoformat() if lead.created_at else None,
    }


def require_test_token(x_test_token: str | None = Header(default=None)) -> None:
    """Test tools are protected: ordinary visitors cannot use them."""
    expected = test_tools_token()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="Test tools disabled: TEST_TOOLS_TOKEN is not configured.",
        )
    if not x_test_token or not secrets.compare_digest(x_test_token, expected):
        raise HTTPException(status_code=401, detail="Invalid or missing test-tools token")


# ---------------------------------------------------------------- public API
@app.get("/health")
def health(session: Session = Depends(get_session)):
    session.execute(select(func.count(Provider.id))).scalar_one()
    return {"ok": True, "service": "prowider-backend"}


@app.get("/api/services")
def list_services(session: Session = Depends(get_session)):
    services = session.execute(select(Service).order_by(Service.id)).scalars().all()
    return [{"id": s.id, "name": s.name} for s in services]


@app.get("/api/providers")
def list_providers(session: Session = Depends(get_session)):
    providers = session.execute(select(Provider).order_by(Provider.id)).scalars().all()
    return [provider_dict(session, p) for p in providers]


@app.post("/api/leads", status_code=201)
def submit_lead(payload: LeadCreate, session: Session = Depends(get_session)):
    if session.get(Service, payload.service_id) is None:
        raise HTTPException(status_code=422, detail="Invalid service_id")
    try:
        lead = create_lead(
            session,
            customer_name=payload.customer_name,
            mobile_number=payload.mobile_number,
            city=payload.city,
            service_id=payload.service_id,
            description=payload.description,
        )
    except DuplicateLeadError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return lead_dict(session, lead)


@app.get("/api/dashboard")
def dashboard(
    search: str = "",
    service_id: int | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=5, ge=1, le=50),
    session: Session = Depends(get_session),
):
    """All 8 providers with quota + their leads (search/filter/pagination).

    The frontend polls this endpoint, so new leads, counts and remaining
    quota appear without a browser refresh.
    """
    providers = session.execute(select(Provider).order_by(Provider.id)).scalars().all()
    result = []
    for provider in providers:
        stmt = (
            select(Lead)
            .join(LeadAssignment, LeadAssignment.lead_id == Lead.id)
            .where(LeadAssignment.provider_id == provider.id)
        )
        count_stmt = (
            select(func.count(Lead.id))
            .join(LeadAssignment, LeadAssignment.lead_id == Lead.id)
            .where(LeadAssignment.provider_id == provider.id)
        )
        if service_id:
            stmt = stmt.where(Lead.service_id == service_id)
            count_stmt = count_stmt.where(Lead.service_id == service_id)
        if search.strip():
            pattern = f"%{search.strip()}%"
            condition = or_(
                Lead.customer_name.ilike(pattern),
                Lead.mobile_number.ilike(pattern),
                Lead.city.ilike(pattern),
                Lead.description.ilike(pattern),
            )
            stmt = stmt.where(condition)
            count_stmt = count_stmt.where(condition)
        total = session.execute(count_stmt).scalar_one()
        leads = (
            session.execute(
                stmt.order_by(Lead.created_at.desc(), Lead.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
            .scalars()
            .all()
        )
        entry = provider_dict(session, provider)
        entry["leads"] = [lead_dict(session, lead) for lead in leads]
        entry["leads_total"] = total
        entry["page"] = page
        entry["page_size"] = page_size
        entry["total_pages"] = max(1, (total + page_size - 1) // page_size)
        result.append(entry)
    return {"providers": result, "page": page, "page_size": page_size}


@app.get("/api/leads/pending")
def pending_leads(session: Session = Depends(get_session)):
    leads = (
        session.execute(
            select(Lead)
            .where(Lead.status == "pending_allocation")
            .order_by(Lead.id)
        )
        .scalars()
        .all()
    )
    return [lead_dict(session, lead) for lead in leads]


# ------------------------------------------------------- subscription/webhook
@app.post("/api/subscribe", status_code=201)
def subscribe(payload: SubscribeCreate, session: Session = Depends(get_session)):
    """Create a pending payment. This alone never activates anything —
    activation happens only in the signed payment webhook."""
    try:
        payment = create_subscription(session, payload.provider_id, payload.amount_paise)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    provider = session.get(Provider, payment.provider_id)
    return {
        "payment_id": payment.id,
        "provider_id": payment.provider_id,
        "provider": provider.name if provider else None,
        "amount_paise": payment.amount_paise,
        "status": payment.status,
        "message": "Pending payment created. Subscription activates only after "
        "the payment gateway webhook confirms success.",
    }


@app.post("/api/webhook/payment-success")
async def payment_webhook(request: Request, session: Session = Depends(get_session)):
    raw_body = await request.body()
    signature = request.headers.get(SIGNATURE_HEADER)
    status_code, body = process_webhook(session, raw_body, signature)
    if status_code != 200:
        raise HTTPException(status_code=status_code, detail=body.get("error", body))
    return body


# ---------------------------------------------------------------- test tools
@app.post("/api/test-tools/generate-leads", dependencies=[Depends(require_test_token)])
def generate_leads(payload: GenerateLeads, session: Session = Depends(get_session)):
    """Generate N leads truly simultaneously (one DB session per thread)."""
    services = session.execute(select(Service).order_by(Service.id)).scalars().all()
    if payload.service_id and session.get(Service, payload.service_id) is None:
        raise HTTPException(status_code=422, detail="Invalid service_id")
    run_id = uuid.uuid4().hex[:8]

    def one(index: int) -> dict:
        service_id = payload.service_id or services[index % len(services)].id
        mobile = f"9{uuid.uuid4().int % 10**9:09d}"
        with SessionLocal() as worker_session:
            try:
                lead = create_lead(
                    worker_session,
                    customer_name=f"Test Customer {run_id}-{index + 1}",
                    mobile_number=mobile,
                    city="Test City",
                    service_id=service_id,
                    description=f"Simultaneous test lead {index + 1} (run {run_id})",
                )
                return {
                    "lead_id": lead.id,
                    "mobile_number": mobile,
                    "service_id": service_id,
                    "status": lead.status,
                    "pending_reason": lead.pending_reason,
                }
            except DuplicateLeadError as exc:
                return {"error": str(exc), "mobile_number": mobile}

    with ThreadPoolExecutor(max_workers=min(payload.count, 20)) as pool:
        results = list(pool.map(one, range(payload.count)))
    return {
        "requested": payload.count,
        "created": sum(1 for r in results if "lead_id" in r),
        "allocated": sum(1 for r in results if r.get("status") == "allocated"),
        "pending_allocation": sum(
            1 for r in results if r.get("status") == "pending_allocation"
        ),
        "errors": [r for r in results if "error" in r],
        "results": results,
    }


@app.post("/api/test-tools/simulate-payment", dependencies=[Depends(require_test_token)])
def simulate_payment(payload: SimulatePayment, session: Session = Depends(get_session)):
    """Simulate the gateway: create pending payment, then deliver a signed
    webhook (optionally duplicated, or with an invalid signature)."""
    try:
        payment = create_subscription(session, payload.provider_id, 49900)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    event_id = f"evt_{uuid.uuid4().hex[:16]}"
    body = json.dumps(
        {"event_id": event_id, "payment_id": payment.id, "status": payload.outcome}
    ).encode()
    signature = "invalid-signature" if payload.invalid_signature else sign_payload(body)

    deliveries = []
    status_code, result = process_webhook(session, body, signature)
    deliveries.append({"http_status": status_code, "result": result})
    if payload.duplicate and not payload.invalid_signature:
        status_code, result = process_webhook(session, body, signature)
        deliveries.append({"http_status": status_code, "result": result})

    provider = session.get(Provider, payload.provider_id)
    session.refresh(provider)
    return {
        "payment_id": payment.id,
        "event_id": event_id,
        "deliveries": deliveries,
        "provider": provider_dict(session, provider),
    }


@app.get("/api/test-tools/quotas", dependencies=[Depends(require_test_token)])
def test_quotas(session: Session = Depends(get_session)):
    providers = session.execute(select(Provider).order_by(Provider.id)).scalars().all()
    return [provider_dict(session, p) for p in providers]


@app.get("/api/test-tools/pending", dependencies=[Depends(require_test_token)])
def test_pending(session: Session = Depends(get_session)):
    return pending_leads(session)


@app.post("/api/test-tools/retry", dependencies=[Depends(require_test_token)])
def test_retry(session: Session = Depends(get_session)):
    return {
        "allocations": retry_pending_allocations(session),
        "notifications": retry_failed_notifications(session),
    }


@app.get("/api/test-tools/payment-history", dependencies=[Depends(require_test_token)])
def payment_history(session: Session = Depends(get_session)):
    payments = (
        session.execute(select(Payment).order_by(Payment.id.desc()).limit(50))
        .scalars()
        .all()
    )
    events = (
        session.execute(
            select(WebhookEvent).order_by(WebhookEvent.id.desc()).limit(50)
        )
        .scalars()
        .all()
    )
    log = (
        session.execute(
            select(PaymentEventLog).order_by(PaymentEventLog.id.desc()).limit(100)
        )
        .scalars()
        .all()
    )
    failed_notifications = (
        session.execute(
            select(Notification).where(Notification.status == "failed")
        )
        .scalars()
        .all()
    )
    return {
        "payments": [
            {
                "id": p.id,
                "provider_id": p.provider_id,
                "amount_paise": p.amount_paise,
                "status": p.status,
                "created_at": p.created_at.isoformat() if p.created_at else None,
            }
            for p in payments
        ],
        "webhook_events": [
            {"event_id": e.event_id, "payment_id": e.payment_id,
             "event_type": e.event_type}
            for e in events
        ],
        "event_log": [
            {"event_id": entry.event_id, "payment_id": entry.payment_id,
             "action": entry.action, "detail": entry.detail}
            for entry in log
        ],
        "failed_notifications": [
            {"id": n.id, "lead_id": n.lead_id, "provider_id": n.provider_id,
             "attempts": n.attempts, "last_error": n.last_error}
            for n in failed_notifications
        ],
    }


@app.post("/api/test-tools/reset", dependencies=[Depends(require_test_token)])
def test_reset(session: Session = Depends(get_session)):
    """Reset demo data (leads/payments/notifications/quotas/rotation).
    Protected by the test-tools token; providers/services are kept."""
    from .models import AllocationState

    for model in (Notification, LeadAssignment, Lead, WebhookEvent,
                  PaymentEventLog, Payment):
        session.query(model).delete()
    for provider in session.execute(select(Provider)).scalars().all():
        provider.quota_used = 0
        provider.is_active = True
        provider.subscription_status = "inactive"
    for state in session.execute(select(AllocationState)).scalars().all():
        state.rotation_index = 0
    session.commit()
    return {"ok": True, "message": "Demo data reset; quotas restored to 10."}
