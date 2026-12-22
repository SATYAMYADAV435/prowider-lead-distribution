from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .config import database_url
from .models import AllocationState, Base, Provider, ProviderService, Service

engine = create_engine(
    database_url(),
    pool_pre_ping=True,
    pool_size=20,
    max_overflow=20,
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

SERVICES = ["Service 1", "Service 2", "Service 3"]
# Provider 1-4 offer Service 1 + 3; Provider 5-8 offer Service 2 + 3.
PROVIDER_SERVICES = {
    1: ["Service 1", "Service 3"],
    2: ["Service 1", "Service 3"],
    3: ["Service 1", "Service 3"],
    4: ["Service 1", "Service 3"],
    5: ["Service 2", "Service 3"],
    6: ["Service 2", "Service 3"],
    7: ["Service 2", "Service 3"],
    8: ["Service 2", "Service 3"],
}
MONTHLY_QUOTA = 10


def init_db() -> None:
    """Create tables and seed services/providers/allocation state.

    Idempotent: safe to run on every startup; existing data (leads,
    quota usage, rotation pointers) is preserved across restarts.
    """
    Base.metadata.create_all(engine)
    with SessionLocal() as session:
        services: dict[str, Service] = {}
        for name in SERVICES:
            svc = session.query(Service).filter_by(name=name).one_or_none()
            if svc is None:
                svc = Service(name=name)
                session.add(svc)
                session.flush()
            services[name] = svc
            if session.get(AllocationState, svc.id) is None:
                session.add(AllocationState(service_id=svc.id, rotation_index=0))

        for number in range(1, 9):
            name = f"Provider {number}"
            provider = session.query(Provider).filter_by(name=name).one_or_none()
            if provider is None:
                provider = Provider(
                    name=name,
                    monthly_quota=MONTHLY_QUOTA,
                    quota_used=0,
                    is_active=True,
                    subscription_status="inactive",
                )
                session.add(provider)
                session.flush()
            for svc_name in PROVIDER_SERVICES[number]:
                exists = session.get(
                    ProviderService, (provider.id, services[svc_name].id)
                )
                if exists is None:
                    session.add(
                        ProviderService(
                            provider_id=provider.id,
                            service_id=services[svc_name].id,
                        )
                    )
        session.commit()


def get_session():
    with SessionLocal() as session:
        yield session
