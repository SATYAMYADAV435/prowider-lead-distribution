"""Subscription payments + simulated gateway webhook.

Security / idempotency design:
- The webhook body is signed with HMAC-SHA256 using a shared secret
  (WEBHOOK_SECRET). The signature is compared in constant time; an
  invalid signature changes nothing and is logged.
- Every gateway event carries a unique event_id stored in webhook_events
  (UNIQUE constraint). A duplicate delivery is detected and returns
  without re-applying any effect, so quota can never reset twice for
  the same event.
- A second, different event for an already-successful payment is also
  refused (already_processed_payment), so quota resets at most once
  per payment.
- Creating a subscription only creates a *pending* payment. Activation
  and quota reset happen exclusively inside the verified webhook.
"""

import hashlib
import hmac
import json

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import webhook_secret
from .models import Payment, PaymentEventLog, Provider, WebhookEvent

SIGNATURE_HEADER = "x-webhook-signature"


def sign_payload(raw_body: bytes, secret: str | None = None) -> str:
    return hmac.new(
        (secret or webhook_secret()).encode(), raw_body, hashlib.sha256
    ).hexdigest()


def verify_signature(raw_body: bytes, signature: str | None) -> bool:
    if not signature:
        return False
    return hmac.compare_digest(sign_payload(raw_body), signature.strip().lower())


def create_subscription(session: Session, provider_id: int, amount_paise: int) -> Payment:
    provider = session.execute(
        select(Provider).where(Provider.id == provider_id).with_for_update()
    ).scalar_one_or_none()
    if provider is None:
        raise LookupError("Provider not found")
    payment = Payment(provider_id=provider.id, amount_paise=amount_paise, status="pending")
    session.add(payment)
    if provider.subscription_status != "active":
        provider.subscription_status = "pending_payment"
    session.commit()
    session.refresh(payment)
    return payment


def _log(session: Session, event_id, payment_id, action, detail=None) -> None:
    session.add(
        PaymentEventLog(
            event_id=event_id, payment_id=payment_id, action=action, detail=detail
        )
    )


def process_webhook(session: Session, raw_body: bytes, signature: str | None) -> tuple[int, dict]:
    """Returns (http_status, response_body)."""
    try:
        payload = json.loads(raw_body.decode() or "{}")
    except (ValueError, UnicodeDecodeError):
        payload = {}
    event_id = str(payload.get("event_id") or "")
    payment_id = payload.get("payment_id")
    status = str(payload.get("status") or "")

    if not verify_signature(raw_body, signature):
        _log(session, event_id or None, payment_id, "invalid_signature",
             "HMAC signature verification failed; no state changed.")
        session.commit()
        return 401, {"ok": False, "error": "Invalid webhook signature"}

    if not event_id or payment_id is None or status not in ("success", "failed"):
        return 422, {
            "ok": False,
            "error": "event_id, payment_id and status (success|failed) are required",
        }

    # Idempotency: this exact gateway event was already processed.
    existing = session.execute(
        select(WebhookEvent).where(WebhookEvent.event_id == event_id)
    ).scalar_one_or_none()
    if existing is not None:
        _log(session, event_id, payment_id, "duplicate_rejected",
             "Duplicate webhook delivery ignored; quota not reset again.")
        session.commit()
        return 200, {"ok": True, "duplicate": True, "event_id": event_id}

    payment = session.execute(
        select(Payment).where(Payment.id == payment_id).with_for_update()
    ).scalar_one_or_none()
    if payment is None:
        return 404, {"ok": False, "error": "Payment not found"}

    # A different event for an already-settled successful payment must
    # not reset quota a second time.
    if payment.status == "success":
        _log(session, event_id, payment_id, "already_processed_payment",
             "Payment already successful; quota not reset again.")
        session.commit()
        return 200, {"ok": True, "duplicate": True, "event_id": event_id,
                     "reason": "payment already processed"}

    provider = session.execute(
        select(Provider).where(Provider.id == payment.provider_id).with_for_update()
    ).scalar_one()

    session.add(
        WebhookEvent(
            event_id=event_id,
            payment_id=payment.id,
            event_type=f"payment.{status}",
            payload=payload,
        )
    )
    try:
        session.flush()  # UNIQUE(event_id) — race-safe idempotency
    except IntegrityError:
        session.rollback()
        _log(session, event_id, payment_id, "duplicate_rejected",
             "Concurrent duplicate webhook ignored.")
        session.commit()
        return 200, {"ok": True, "duplicate": True, "event_id": event_id}

    if status == "success":
        payment.status = "success"
        provider.subscription_status = "active"
        provider.quota_used = 0  # monthly quota reset to full 10
        provider.is_active = True
        _log(session, event_id, payment_id, "processed_success",
             f"Subscription activated for {provider.name}; quota reset to "
             f"{provider.monthly_quota}.")
        result = {
            "ok": True,
            "duplicate": False,
            "event_id": event_id,
            "payment_id": payment.id,
            "provider": provider.name,
            "subscription_status": provider.subscription_status,
            "remaining_quota": provider.remaining_quota,
        }
    else:
        payment.status = "failed"
        if provider.subscription_status == "pending_payment":
            provider.subscription_status = "inactive"
        _log(session, event_id, payment_id, "processed_failed",
             "Payment failed; subscription not activated, quota unchanged.")
        result = {
            "ok": True,
            "duplicate": False,
            "event_id": event_id,
            "payment_id": payment.id,
            "provider": provider.name,
            "subscription_status": provider.subscription_status,
            "remaining_quota": provider.remaining_quota,
        }
    session.commit()
    return 200, result
