#!/bin/sh
# Punto de entrada del contenedor: "web" (gunicorn), "worker" (django-q) o cualquier comando.
set -e

wait_for_db() {
  python - <<'PY'
import os, sys, time
import django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from django.db import connection
for i in range(30):
    try:
        connection.ensure_connection()
        sys.exit(0)
    except Exception as exc:  # noqa: BLE001
        print(f"Esperando a PostgreSQL ({exc})...", flush=True)
        time.sleep(2)
sys.exit(1)
PY
}

case "$1" in
  web)
    wait_for_db
    python manage.py migrate --noinput
    python manage.py seed_base
    python manage.py setup_schedules
    exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 \
      --workers "${GUNICORN_WORKERS:-3}" --threads "${GUNICORN_THREADS:-2}" --timeout 60 \
      --max-requests 1000 --max-requests-jitter 100 --access-logfile - --forwarded-allow-ips="*"
    ;;
  worker)
    wait_for_db
    exec python manage.py qcluster
    ;;
  *)
    exec "$@"
    ;;
esac
