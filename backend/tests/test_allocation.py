from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from app.allocation import DuplicateLeadError, create_lead
from app.db import SessionLocal
from app.models import Lead, LeadAssignment, Provider
from tests.conftest import service_id, submit


def test_service1_mandatory_provider1_plus_two_from_pool(client):
    response = submit(client, "Service 1", "9000000001")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "allocated"
    assert len(body["assigned_providers"]) == 3
    assert "Provider 1" in body["assigned_providers"]
    others = set(body["assigned_providers"]) - {"Provider 1"}
    assert others <= {"Provider 2", "Provider 3", "Provider 4"}


def test_service2_mandatory_provider5_plus_two_from_pool(client):
    body = submit(client, "Service 2", "9000000002").json()
    assert body["status"] == "allocated"
    assert "Provider 5" in body["assigned_providers"]
    others = set(body["assigned_providers"]) - {"Provider 5"}
    assert others <= {"Provider 6", "Provider 7", "Provider 8"}


def test_service3_mandatory_provider1_and_4_plus_one_from_pool(client):
    body = submit(client, "Service 3", "9000000003").json()
    assert body["status"] == "allocated"
    assert {"Provider 1", "Provider 4"} <= set(body["assigned_providers"])
    others = set(body["assigned_providers"]) - {"Provider 1", "Provider 4"}
    assert others <= {
        "Provider 2", "Provider 3", "Provider 5",
        "Provider 6", "Provider 7", "Provider 8",
    }


def test_duplicate_mobile_same_service_rejected_other_service_allowed(client):
    assert submit(client, "Service 1", "9999999999").status_code == 201
    duplicate = submit(client, "Service 1", "9999999999")
    assert duplicate.status_code == 409
    assert submit(client, "Service 2", "9999999999").status_code == 201


def test_rotation_is_fair_across_pool(client):
    pool_counts = Counter()
    for i in range(6):
        body = submit(client, "Service 1", f"910000000{i}").json()
        for name in body["assigned_providers"]:
            if name != "Provider 1":
                pool_counts[name] += 1
    # 6 leads x 2 pool slots over 3 providers = 4 each if perfectly fair.
    assert pool_counts == {"Provider 2": 4, "Provider 3": 4, "Provider 4": 4}


def test_quota_never_exceeded_and_pending_with_reason(client, session):
    # Provider 1 is mandatory for Service 1 with quota 10.
    for i in range(10):
        body = submit(client, "Service 1", f"92000000{i:02d}").json()
        assert body["status"] == "allocated"
    eleventh = submit(client, "Service 1", "9200000099").json()
    assert eleventh["status"] == "pending_allocation"
    assert "Provider 1" in eleventh["pending_reason"]
    assert eleventh["assigned_providers"] == []  # no partial allocation

    provider1 = session.query(Provider).filter_by(name="Provider 1").one()
    assert provider1.quota_used == 10
    for provider in session.query(Provider).all():
        assert provider.quota_used <= provider.monthly_quota


def test_inactive_mandatory_provider_makes_lead_pending(client, session):
    provider5 = session.query(Provider).filter_by(name="Provider 5").one()
    provider5.is_active = False
    session.commit()
    body = submit(client, "Service 2", "9300000001").json()
    assert body["status"] == "pending_allocation"
    assert "inactive" in body["pending_reason"]


def test_simultaneous_leads_no_duplicates_no_quota_breach(client, session):
    sid = service_id(client, "Service 3")

    def one(i: int):
        with SessionLocal() as worker:
            try:
                lead = create_lead(
                    worker,
                    customer_name=f"Concurrent {i}",
                    mobile_number=f"94000000{i:02d}",
                    city="Pune",
                    service_id=sid,
                    description="Simultaneous enquiry",
                )
                return lead.status
            except DuplicateLeadError:
                return "duplicate"

    with ThreadPoolExecutor(max_workers=20) as pool:
        statuses = list(pool.map(one, range(20)))

    assert session.query(Lead).count() == 20
    assignments = session.query(LeadAssignment).all()
    pairs = [(a.lead_id, a.provider_id) for a in assignments]
    assert len(pairs) == len(set(pairs))  # no duplicate assignments
    for provider in session.query(Provider).all():
        assert provider.quota_used <= 10
    # Every allocated lead has exactly 3 assignments; pending have 0.
    per_lead = Counter(a.lead_id for a in assignments)
    for lead in session.query(Lead).all():
        expected = 3 if lead.status == "allocated" else 0
        assert per_lead.get(lead.id, 0) == expected
    assert statuses.count("allocated") >= 1


def test_simultaneous_same_mobile_same_service_only_one_wins(client, session):
    sid = service_id(client, "Service 1")

    def one(_: int):
        with SessionLocal() as worker:
            try:
                create_lead(
                    worker,
                    customer_name="Same Person",
                    mobile_number="9555555555",
                    city="Delhi",
                    service_id=sid,
                    description="Duplicate race enquiry",
                )
                return "created"
            except DuplicateLeadError:
                return "duplicate"

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(one, range(10)))
    assert results.count("created") == 1
    assert results.count("duplicate") == 9
    assert session.query(Lead).count() == 1
