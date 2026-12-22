import json

from app.models import LeadAssignment, Notification, Provider
from app.payments import sign_payload
from tests.conftest import submit

TOKEN = {"X-Test-Token": "test-token"}


def _provider(client, name):
    return next(p for p in client.get("/api/providers").json() if p["name"] == name)


def _subscribe(client, provider_id):
    response = client.post("/api/subscribe", json={"provider_id": provider_id})
    assert response.status_code == 201
    return response.json()


def _webhook(client, payment_id, status="success", event_id="evt_1", signature=None):
    body = json.dumps(
        {"event_id": event_id, "payment_id": payment_id, "status": status}
    ).encode()
    return client.post(
        "/api/webhook/payment-success",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Webhook-Signature": signature if signature is not None else sign_payload(body),
        },
    )


def test_subscribe_alone_does_not_activate_or_reset(client):
    submit(client, "Service 1", "9600000001")
    provider1 = _provider(client, "Provider 1")
    assert provider1["remaining_quota"] == 9
    _subscribe(client, provider1["id"])
    after = _provider(client, "Provider 1")
    assert after["subscription_status"] == "pending_payment"
    assert after["remaining_quota"] == 9  # unchanged until webhook


def test_valid_webhook_activates_and_resets_quota(client):
    submit(client, "Service 1", "9600000002")
    provider1 = _provider(client, "Provider 1")
    payment = _subscribe(client, provider1["id"])
    response = _webhook(client, payment["payment_id"])
    assert response.status_code == 200
    assert response.json()["duplicate"] is False
    after = _provider(client, "Provider 1")
    assert after["subscription_status"] == "active"
    assert after["remaining_quota"] == 10


def test_invalid_signature_rejected_and_changes_nothing(client):
    submit(client, "Service 1", "9600000003")
    provider1 = _provider(client, "Provider 1")
    payment = _subscribe(client, provider1["id"])
    response = _webhook(client, payment["payment_id"], signature="bad-signature")
    assert response.status_code == 401
    after = _provider(client, "Provider 1")
    assert after["subscription_status"] == "pending_payment"
    assert after["remaining_quota"] == 9


def test_duplicate_webhook_does_not_reset_twice(client):
    provider1 = _provider(client, "Provider 1")
    payment = _subscribe(client, provider1["id"])
    assert _webhook(client, payment["payment_id"], event_id="evt_dup").status_code == 200
    # Consume quota after activation.
    submit(client, "Service 1", "9600000004")
    assert _provider(client, "Provider 1")["remaining_quota"] == 9
    # Same event delivered again: must be ignored.
    duplicate = _webhook(client, payment["payment_id"], event_id="evt_dup")
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True
    assert _provider(client, "Provider 1")["remaining_quota"] == 9
    # A different event for the same settled payment is also refused.
    again = _webhook(client, payment["payment_id"], event_id="evt_other")
    assert again.json()["duplicate"] is True
    assert _provider(client, "Provider 1")["remaining_quota"] == 9


def test_failed_payment_does_not_activate_or_reset(client):
    submit(client, "Service 1", "9600000005")
    provider1 = _provider(client, "Provider 1")
    payment = _subscribe(client, provider1["id"])
    response = _webhook(client, payment["payment_id"], status="failed", event_id="evt_fail")
    assert response.status_code == 200
    after = _provider(client, "Provider 1")
    assert after["subscription_status"] == "inactive"
    assert after["remaining_quota"] == 9


def test_notification_failure_recorded_and_retry_no_duplicate_assignments(client, session):
    body = submit(
        client, "Service 1", "9600000006",
        description="Please help NOTIFY_FAIL simulated email failure",
    ).json()
    assert body["status"] == "allocated"
    failed = session.query(Notification).filter_by(status="failed").all()
    assert len(failed) == 3
    assignments_before = session.query(LeadAssignment).count()

    response = client.post("/api/test-tools/retry", headers=TOKEN)
    assert response.status_code == 200
    assert response.json()["notifications"]["count"] == 3
    session.expire_all()
    assert session.query(Notification).filter_by(status="failed").count() == 0
    assert session.query(LeadAssignment).count() == assignments_before


def test_pending_allocation_retry_after_quota_reset(client):
    for i in range(10):
        submit(client, "Service 1", f"97000000{i:02d}")
    pending = submit(client, "Service 1", "9700000099").json()
    assert pending["status"] == "pending_allocation"

    # Reset Provider 1 quota via subscribe + signed webhook, then retry.
    # Pool providers 2/3/4 also need headroom: 10 leads used ~7 each, ok.
    provider1 = _provider(client, "Provider 1")
    payment = _subscribe(client, provider1["id"])
    _webhook(client, payment["payment_id"], event_id="evt_reset")
    response = client.post("/api/test-tools/retry", headers=TOKEN)
    assert pending["id"] in response.json()["allocations"]["allocated_lead_ids"]


def test_test_tools_require_token(client):
    assert client.get("/api/test-tools/quotas").status_code == 401
    assert client.get(
        "/api/test-tools/quotas", headers={"X-Test-Token": "wrong"}
    ).status_code == 401
    assert client.get("/api/test-tools/quotas", headers=TOKEN).status_code == 200


def test_generate_20_simultaneous_via_test_tools(client):
    response = client.post(
        "/api/test-tools/generate-leads",
        json={"count": 20},
        headers=TOKEN,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == 20
    assert body["errors"] == []
    for provider in client.get("/api/providers").json():
        assert provider["remaining_quota"] >= 0
        assert provider["quota_used"] <= 10
