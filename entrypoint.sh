#!/bin/sh
set -e

# Wait until the database accepts connections.
python - <<'PY'
import os, socket, sys, time
host = os.environ.get("POSTGRES_HOST", "db")
port = int(os.environ.get("POSTGRES_PORT", "5432"))
if os.environ.get("DATABASE_URL", "").startswith("sqlite"):
    sys.exit(0)
for attempt in range(60):
    try:
        socket.create_connection((host, port), timeout=2).close()
        sys.exit(0)
    except OSError:
        print(f"Waiting for database at {host}:{port}...", flush=True)
        time.sleep(1)
print("Database did not become available in time.", file=sys.stderr)
sys.exit(1)
PY

# Only the web container runs migrations and collects static files.
if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput
fi

exec "$@"
