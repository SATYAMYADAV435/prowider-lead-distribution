"""Dev helper: boot a throwaway local PostgreSQL (pgserver) and print its
DATABASE_URL. For local development/testing only — production must use a
real hosted PostgreSQL via DATABASE_URL.

Usage: python scripts/dev_db.py   (keeps running; Ctrl+C to stop)
Then in another terminal:
  DATABASE_URL=<printed url> WEBHOOK_SECRET=dev-secret \
  TEST_TOOLS_TOKEN=dev-token uvicorn app.main:app --port 8000
"""

import tempfile
import time

import pgserver

server = pgserver.get_server(tempfile.mkdtemp(prefix="prowider-dev-pg-"))
print(f"DATABASE_URL={server.get_uri()}", flush=True)
print("Local PostgreSQL running. Press Ctrl+C to stop.", flush=True)
try:
    while True:
        time.sleep(3600)
except KeyboardInterrupt:
    pass
