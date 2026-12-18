#!/usr/bin/env bash
# Actualiza el servidor con la última versión de main. Ejecutar en el Droplet dentro del repo.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "==> Respaldo previo"
./scripts/backup.sh
echo "==> Bajando cambios"
git fetch origin main && git reset --hard origin/main
echo "==> Construyendo y reiniciando"
docker compose build web
docker compose up -d
docker compose ps
echo "==> Comprobando salud"
sleep 8
docker compose exec -T web python -c "import urllib.request;print(urllib.request.urlopen('http://localhost:8000/salud/').read())"
docker image prune -f >/dev/null
