#!/usr/bin/env bash
# Restaura un respaldo:  ./scripts/restore.sh backups/osfin-db-AAAAMMDD-HHMMSS.sql.gz.enc [backups/osfin-media-....tar.gz.enc]
# ¡Reemplaza los datos actuales! Detén web y worker antes.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
DB_FILE="${1:?Indica el archivo de base de datos}"
read -r -p "Esto BORRA la base actual y restaura $DB_FILE. Escribe RESTAURAR para continuar: " ok
[ "$ok" = "RESTAURAR" ] || exit 1
docker compose stop web worker
DB="${APP_DB_NAME:-osfin}"; USER_APP="${APP_DB_USER:-osfin}"
docker compose exec -T db psql -U postgres -c "DROP DATABASE IF EXISTS \"$DB\";" -c "CREATE DATABASE \"$DB\" OWNER \"$USER_APP\";"
openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_PASSPHRASE -in "$DB_FILE" | gunzip \
  | docker compose exec -T -e PGOPTIONS="-c osfin.rls_bypass=on" db psql -U "$USER_APP" -d "$DB" -v ON_ERROR_STOP=1 -q
if [ -n "${2:-}" ]; then
  docker compose start web
  openssl enc -d -aes-256-cbc -pbkdf2 -pass env:BACKUP_PASSPHRASE -in "$2" | docker compose exec -T web tar -C /app -xzf -
fi
docker compose up -d
echo "Restauración completa."
