# Prowider — Lead Generation & Automatic Distribution System

A mini lead-distribution platform built for the Full Stack Developer
internship evaluation. Customers submit service enquiries; every enquiry
is automatically distributed to **exactly three eligible providers** using
mandatory-provider rules, fair persistent rotation, and monthly quotas —
reliably, even when 20 leads arrive simultaneously.

**Live demo:** https://prowider-frontend-31ll.onrender.com
**Test-tools token:** _shared separately with the evaluator (never committed)_

## Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js 15 (React 19, TypeScript, App Router) |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2 |
| Database | PostgreSQL (required — no SQLite/in-memory/JSON storage) |
| Deployment | Frontend on Vercel (free), backend on Render (free), Postgres on Neon/Render/Supabase (free) |

## Features

- **`/request-service`** — public enquiry form (name, mobile, city,
  service type, description) with validation. Duplicate rule enforced in
  the database: the same mobile cannot enquire twice for the same
  service, but can enquire for different services.
- **Automatic distribution** — exactly 3 providers per lead:
  - Service 1 → Provider 1 (mandatory) + 2 rotating from Providers 2, 3, 4
  - Service 2 → Provider 5 (mandatory) + 2 rotating from Providers 6, 7, 8
  - Service 3 → Providers 1 and 4 (mandatory) + 1 rotating from
    Providers 2, 3, 5, 6, 7, 8
  - Providers 1–4 offer Service 1+3, Providers 5–8 offer Service 2+3,
    monthly quota 10 each. Inactive/quota-exhausted providers receive no
    leads. If a mandatory provider is unavailable (or fewer than 3
    eligible providers exist), the lead is stored as
    `pending_allocation` with a clear reason instead of silently
    breaking the rules.
- **`/dashboard`** — all 8 providers in one dashboard: services, quota,
  total received, remaining quota, lead list (customer, mobile, city,
  service, description, date), with search, service filter and
  pagination. It polls the API every 3 seconds, so new leads, counts and
  quota update **without a browser refresh**.
- **Subscription + payment webhook simulation** — `POST /api/subscribe`
  creates a *pending* payment only. Activation and quota reset happen
  exclusively in `POST /api/webhook/payment-success` after HMAC-SHA256
  signature verification. Duplicate webhooks and invalid signatures are
  rejected/logged; failed payments never activate anything.
- **`/test-tools`** — token-protected evaluation panel: generate 1 / 10 /
  20 simultaneous leads, simulate payment success/failure, duplicate
  webhook, invalid signature, view quotas, view pending allocations,
  retry failed allocations/notifications, view payment history, reset
  demo data.
- **Error recovery** — provider email notifications are recorded per
  assignment. A failed notification never loses the lead or assignments;
  it can be retried without creating duplicate assignments. (Demo hook:
  put `NOTIFY_FAIL` in an enquiry description to simulate a first-attempt
  email failure, then use Test Tools → Retry.)

## Repository layout

```
backend/
  app/
    main.py        FastAPI routes (public API, webhook, test tools)
    allocation.py  Lead creation + distribution engine (transactions/locks)
    payments.py    Subscriptions + signed, idempotent webhook processing
    models.py      SQLAlchemy models & constraints
    db.py          Engine, session, idempotent seeding
    config.py      Environment configuration
  tests/           pytest suite (real PostgreSQL via pgserver harness)
frontend/
  app/             /, /request-service, /dashboard, /test-tools
  lib/api.ts       Typed API client (NEXT_PUBLIC_API_URL)
render.yaml        Render Blueprint for the backend
EXPLANATION.md     Setup + allocation/concurrency/webhook explanation
```

## Local setup

Prerequisites: Python 3.11+, Node 20+, and a PostgreSQL database
(local Postgres, or a free Neon/Supabase/Render database).

### Backend

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then edit DATABASE_URL, secrets, token
export $(grep -v '^#' .env | xargs)
uvicorn app.main:app --reload --port 8000
```

On startup the backend creates tables and seeds 3 services, 8 providers,
their service mappings and rotation state (idempotently — restarting
preserves leads, quotas and rotation pointers).

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev                  # http://localhost:3000
```

### Tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest tests -q
```

Tests run against a **real PostgreSQL** instance (the `pgserver`
test-harness dependency boots a throwaway local Postgres), so unique
constraints and `SELECT ... FOR UPDATE` locking behave exactly as in
production. The application itself refuses to run on SQLite/in-memory
storage.

Frontend checks: `npm run lint`, `npm run typecheck`, `npm run build`.

## Environment variables

Backend (`backend/.env.example`):

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL URL, e.g. `postgresql+psycopg://user:pass@host:5432/prowider` (required) |
| `WEBHOOK_SECRET` | Shared secret for HMAC-SHA256 webhook signatures |
| `TEST_TOOLS_TOKEN` | Token required by `/test-tools` (`X-Test-Token` header) |
| `CORS_ORIGINS` | Comma-separated allowed frontend origins |

Frontend (`frontend/.env.example`):

| Variable | Purpose |
|---|---|
| `NEXT_PUBLIC_API_URL` | Public backend URL, no trailing slash |

## Deployment (free tier)

1. **Database** — create a free PostgreSQL database (Neon, Supabase or
   Render Postgres) and copy its connection string.
2. **Backend (Render)** — New → Blueprint → this repo (`render.yaml`), or
   a Python web service with root directory `backend`, build
   `pip install -r requirements.txt`, start
   `uvicorn app.main:app --host 0.0.0.0 --port $PORT`. Set
   `DATABASE_URL`, `WEBHOOK_SECRET`, `TEST_TOOLS_TOKEN`, and
   `CORS_ORIGINS` (your Vercel URL).
3. **Frontend (Vercel)** — import this repo, set root directory
   `frontend`, framework Next.js, env `NEXT_PUBLIC_API_URL` = the Render
   backend URL. Deploy, then update backend `CORS_ORIGINS` with the
   Vercel URL and redeploy the backend.

Note: Render's free tier sleeps when idle, so the first request after a
pause can take ~30–60 seconds.

## API documentation

Interactive docs are served by FastAPI at `/docs` on the backend.

| Method & path | Auth | Description |
|---|---|---|
| `GET /health` | — | Health check (also verifies DB) |
| `GET /api/services` | — | List the 3 services |
| `GET /api/providers` | — | Providers with quota/subscription summary |
| `POST /api/leads` | — | Submit enquiry; auto-distributes. `201` with assigned providers or `pending_allocation` + reason; `409` on duplicate mobile+service |
| `GET /api/dashboard?search=&service_id=&page=&page_size=` | — | All providers + paginated/filtered leads |
| `GET /api/leads/pending` | — | Leads pending allocation, with reasons |
| `POST /api/subscribe` | — | `{provider_id, amount_paise?}` → creates **pending** payment; never activates |
| `POST /api/webhook/payment-success` | HMAC header | Simulated gateway callback; see below |
| `POST /api/test-tools/generate-leads` | `X-Test-Token` | `{count, service_id?}` — generate leads simultaneously (separate DB session per thread) |
| `POST /api/test-tools/simulate-payment` | `X-Test-Token` | `{provider_id, outcome, duplicate?, invalid_signature?}` |
| `GET /api/test-tools/quotas` | `X-Test-Token` | Provider quotas |
| `GET /api/test-tools/pending` | `X-Test-Token` | Pending allocations |
| `POST /api/test-tools/retry` | `X-Test-Token` | Retry pending allocations + failed notifications |
| `GET /api/test-tools/payment-history` | `X-Test-Token` | Payments, webhook events, audit log, failed notifications |
| `POST /api/test-tools/reset` | `X-Test-Token` | Reset demo data (leads/payments/quotas/rotation) |

### Webhook format

```
POST /api/webhook/payment-success
X-Webhook-Signature: <hex HMAC-SHA256 of the raw body, key = WEBHOOK_SECRET>
Content-Type: application/json

{"event_id": "evt_123", "payment_id": 1, "status": "success"}
```

`status` is `success` or `failed`. Responses: `200` processed,
`200 {"duplicate": true}` for an already-processed event/payment,
`401` for an invalid signature (nothing changes), `404` unknown payment,
`422` malformed payload.

## Database design

| Table | Purpose / key constraints |
|---|---|
| `services` | Service 1/2/3, unique name |
| `providers` | Name (unique), `monthly_quota=10`, `quota_used`, `is_active`, `subscription_status` |
| `provider_services` | Many-to-many provider ↔ service, composite PK |
| `allocation_state` | One row per service: persistent `rotation_index` for fair allocation |
| `leads` | Enquiry; **UNIQUE(mobile_number, service_id)**; `status`, `pending_reason` |
| `lead_assignments` | **UNIQUE(lead_id, provider_id)** — a provider can never get the same lead twice |
| `notifications` | Per-assignment email status/attempts/error; UNIQUE(lead, provider, channel) |
| `payments` | Subscription payments: pending → success/failed |
| `webhook_events` | **UNIQUE(event_id)** — the idempotency record for gateway events |
| `payment_event_log` | Append-only audit history incl. duplicates & invalid signatures |

## Allocation & concurrency handling

Each lead is created and allocated in **one database transaction**:
insert lead (unique constraint rejects duplicate mobile+service, even in
a race) → lock the service's `allocation_state` row
(`SELECT ... FOR UPDATE`, serialising rotation decisions) → lock the
candidate provider rows **in ascending id order** (consistent lock
ordering prevents deadlocks across services) → check mandatory/pool
eligibility (active, offers the service, `quota_used < 10`) → insert
exactly 3 assignments + notifications, increment `quota_used` counters,
advance the persistent rotation pointer → commit. If the rules cannot be
satisfied, the lead commits as `pending_allocation` with a reason and
**zero** assignments — never a partial allocation, never a quota breach,
never a duplicate. Rotation state and quotas live in PostgreSQL, so
fairness and data survive restarts. Pending leads can be retried from
Test Tools after a quota reset; already-allocated leads are untouched.

## Webhook security & duplicate-event prevention

- **Signature:** HMAC-SHA256 over the raw request body with
  `WEBHOOK_SECRET`, compared in constant time. A frontend "payment
  success" message alone can never activate a subscription.
- **Idempotency:** each gateway `event_id` is stored once
  (UNIQUE constraint, race-safe). A duplicate delivery returns
  `{"duplicate": true}` without re-applying effects, and a second event
  for an already-successful payment is also refused — quota resets at
  most once per payment.
- **Failures:** a `failed` event marks the payment failed and leaves
  subscription/quota unchanged. Every attempt (processed, duplicate,
  invalid signature) is written to `payment_event_log` for audit.
- **Test tools protection:** all `/api/test-tools/*` endpoints require
  the `X-Test-Token` header matching `TEST_TOOLS_TOKEN`, so ordinary
  visitors cannot activate subscriptions or flood leads.

## Known limitations

- Provider email is simulated (recorded in `notifications`); no real
  email provider is wired up.
- Dashboard auto-update uses 3-second polling (allowed by the brief)
  instead of WebSockets.
- Tables are created/seeded on startup (`create_all` + idempotent seed)
  rather than via Alembic migrations — appropriate for this mini-system.
