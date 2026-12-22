import os


def database_url() -> str:
    """Return the PostgreSQL URL. The app refuses non-Postgres databases.

    SQLite is accepted only when ALLOW_SQLITE_FOR_TESTS=1, which exists
    purely as a test-harness escape hatch and must never be set in a
    deployed environment (the assignment forbids SQLite/in-memory data).
    """
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not set. Prowider requires PostgreSQL, "
            "e.g. postgresql+psycopg://user:pass@host:5432/prowider"
        )
    if url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("sqlite") and os.environ.get("ALLOW_SQLITE_FOR_TESTS") != "1":
        raise RuntimeError(
            "SQLite is not allowed for application data; set a PostgreSQL DATABASE_URL."
        )
    if not (url.startswith("postgresql") or url.startswith("sqlite")):
        raise RuntimeError("DATABASE_URL must be a PostgreSQL connection string.")
    return url


def webhook_secret() -> str:
    return os.environ.get("WEBHOOK_SECRET", "dev-webhook-secret-change-me")


def test_tools_token() -> str:
    return os.environ.get("TEST_TOOLS_TOKEN", "")


def cors_origins() -> list[str]:
    raw = os.environ.get("CORS_ORIGINS", "http://localhost:3000")
    return [o.strip() for o in raw.split(",") if o.strip()]
