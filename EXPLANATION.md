# Prowider — Setup Instructions & Technical Explanation

**Candidate:** Satyam
**Project:** Mini Lead Distribution System (Prowider)
**Live demo URL:** https://prowider-frontend-31ll.onrender.com
**GitHub repository:** https://github.com/SATYAMYADAV435/prowider-lead-distribution
**Test-tools token:** `prowider-test-ec9bdd77` — enter it on the /test-tools page

## 1. Setup instructions

### Stack
- Frontend: Next.js 15 (React, TypeScript) — deployed on Vercel (free)
- Backend: Python 3.12 + FastAPI + SQLAlchemy 2 — deployed on Render (free)
- Database: PostgreSQL (free tier) — mandatory per the assignment; no
  SQLite, in-memory or JSON storage is used for application data.

### Run locally
1. Create a PostgreSQL database (local Postgres or a free
   Neon/Supabase/Render database).
2. Backend:
   ```bash
   cd backend
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env   # set DATABASE_URL, WEBHOOK_SECRET,
                          # TEST_TOOLS_TOKEN, CORS_ORIGINS
   export $(grep -v '^#' .env | xargs)
   uvicorn app.main:app --reload --port 8000
   ```
   Tables are created and seeded automatically on startup: 3 services,
   8 providers (quota 10 each), provider-service mappings
   (Providers 1–4 → Service 1+3, Providers 5–8 → Service 2+3) and
   rotation state. Seeding is idempotent, so restarts preserve data.
3. Frontend:
   ```bash
   cd frontend
   npm install
   cp .env.example .env.local   # NEXT_PUBLIC_API_URL=http://localhost:8000
   npm run dev                  # http://localhost:3000
   ```
4. Tests (real PostgreSQL via the `pgserver` test harness):
   ```bash
   cd backend && pip install -r requirements-dev.txt
   python -m pytest tests -q
   ```

### Deployment
- Database: free PostgreSQL (Neon/Render/Supabase); copy the connection
  string into the backend's `DATABASE_URL`.
- Backend on Render using `render.yaml` (root `backend`, start
  `uvicorn app.main:app --host 0.0.0.0 --port $PORT`), with env vars
  `DATABASE_URL`, `WEBHOOK_SECRET`, `TEST_TOOLS_TOKEN`, `CORS_ORIGINS`.
- Frontend on Vercel (root directory `frontend`) with
  `NEXT_PUBLIC_API_URL` pointing at the backend; then set the backend's
  `CORS_ORIGINS` to the Vercel URL.
- Note: Render free tier sleeps when idle; the first request may take
  ~30–60 seconds.

### How to evaluate
1. Open `/request-service`, submit an enquiry → it is assigned to
   exactly 3 providers (shown on screen). Submit again with the same
   mobile + same service → rejected as duplicate; same mobile +
   different service → allowed.
2. Keep `/dashboard` open in another tab → the lead, counts and
   remaining quota appear automatically (3-second polling), no refresh.
   Search, service filter and pagination are on the dashboard.
3. Open `/test-tools`, enter the token, and try: generate 1/10/20
   simultaneous leads, simulate payment success/failure, duplicate
   webhook, invalid signature, view quotas/pending allocations, retry
   failed allocations/notifications, view payment history.
4. To see notification-failure recovery, submit an enquiry whose
   description contains `NOTIFY_FAIL`, then use Test Tools → Retry.

## 2. Database design (brief)

- `services`, `providers` (quota 10, `quota_used`, `is_active`,
  `subscription_status`), `provider_services` (many-to-many).
- `leads` with **UNIQUE(mobile_number, service_id)** — the duplicate
  rule at database level; `status` is `allocated` or
  `pending_allocation` with a `pending_reason`.
- `lead_assignments` with **UNIQUE(lead_id, provider_id)** — no provider
  ever receives the same lead twice.
- `allocation_state` — one row per service holding the persistent
  rotation pointer, so fair allocation survives restarts.
- `notifications` — per-assignment email status/attempts/last error.
- `payments`, `webhook_events` (**UNIQUE(event_id)** for idempotency),
  `payment_event_log` (append-only audit of every webhook attempt).

## 3. Lead distribution & concurrency handling

Rules: Service 1 → Provider 1 + 2 rotating from {2,3,4}; Service 2 →
Provider 5 + 2 rotating from {6,7,8}; Service 3 → Providers 1 and 4 +
1 rotating from {2,3,5,6,7,8}. Exactly 3 providers, quota 10/month,
inactive providers excluded.

Each lead is inserted and allocated in **one transaction**:
1. Insert the lead — the unique constraint rejects duplicate
   mobile+service even under simultaneous submissions.
2. Lock the service's `allocation_state` row (`SELECT ... FOR UPDATE`)
   so rotation decisions for that service are serialised.
3. Lock candidate provider rows in ascending id order (consistent lock
   ordering avoids deadlocks when services share providers).
4. Check mandatory providers first. If any mandatory provider is
   inactive or quota-exhausted, or fewer than 3 eligible providers
   exist, the lead is saved as `pending_allocation` with the reason and
   zero assignments — rules are never silently broken and allocations
   are never partial.
5. Otherwise pick the remaining slots by scanning the pool from the
   persistent rotation pointer (wrapping once), skipping ineligible
   providers; insert the 3 assignments and notifications, increment
   `quota_used` under the row locks, advance the rotation pointer past
   the last pick, and commit.

Because quota counters are only changed while holding provider row
locks, 20 simultaneous leads cannot breach quota, duplicate an
assignment, or leave inconsistent records. Pending leads can be retried
from Test Tools after a quota reset; retries never duplicate
assignments. A failed provider-email notification is recorded in
`notifications` and can be retried the same way — the lead and its
assignments are never lost.

## 4. Webhook security & duplicate-event prevention

- `POST /api/subscribe` only creates a **pending** payment. Nothing is
  activated by the frontend.
- `POST /api/webhook/payment-success` (simulated gateway callback)
  requires header `X-Webhook-Signature` = hex HMAC-SHA256 of the raw
  body using the shared `WEBHOOK_SECRET`, verified in constant time.
  Invalid signatures return 401, change nothing, and are logged.
- **Idempotency:** every event has a unique `event_id` stored in
  `webhook_events` (UNIQUE constraint). A duplicate delivery returns
  `{"duplicate": true}` without re-applying effects; a different event
  for an already-successful payment is also refused. Quota therefore
  resets at most once per payment.
- On verified success: payment → `success`, subscription → `active`,
  `quota_used` → 0 (full quota of 10 restored). On failure: payment →
  `failed`, subscription/quota unchanged. All attempts are kept in
  `payment_event_log` as payment event history.
- The `/test-tools` panel and APIs require the `X-Test-Token` header
  matching `TEST_TOOLS_TOKEN`, so ordinary visitors cannot simulate
  payments or activate subscriptions.

## 5. API summary

`GET /health`, `GET /api/services`, `GET /api/providers`,
`POST /api/leads`, `GET /api/dashboard` (search/filter/pagination),
`GET /api/leads/pending`, `POST /api/subscribe`,
`POST /api/webhook/payment-success`, and token-protected
`/api/test-tools/*` (generate-leads, simulate-payment, quotas, pending,
retry, payment-history, reset). Interactive documentation is available
at the backend's `/docs` page. Full details are in the repository
README.
