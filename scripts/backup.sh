#!/usr/bin/env bash
# Respaldo cifrado de la base de datos y de los archivos (comprobantes cifrados).
# Programar a diario:  crontab -e  →  30 3 * * * /home/osfin/osfin/scripts/backup.sh >> /home/osfin/backup.log 2>&1
# Requiere BACKUP_PASSPHRASE en .env. Opcional: BACKUP_S3_URI + credenciales de aws-cli para copia fuera del servidor
# (DigitalOcean Spaces es compatible: BACKUP_S3_ENDPOINT=https://nyc3.digitaloceanspaces.com).
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
: "${BACKUP_PASSPHRASE:?Falta BACKUP_PASSPHRASE en .env}"
DEST="${BACKUP_DIR:-./backups}"; mkdir -p "$DEST"
STAMP=$(date +%Y%m%d-%H%M%S)
DB_FILE="$DEST/osfin-db-$STAMP.sql.gz.enc"
MEDIA_FILE="$DEST/osfin-media-$STAMP.tar.gz.enc"

docker compose exec -T db pg_dump -U postgres --no-owner --format=plain "${APP_DB_NAME:-osfin}" | gzip \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_PASSPHRASE -out "$DB_FILE"
docker compose exec -T web tar -C /app -czf - media \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -pass env:BACKUP_PASSPHRASE -out "$MEDIA_FILE"
echo "Respaldo: $DB_FILE $MEDIA_FILE"

if [ -n "${BACKUP_S3_URI:-}" ] && command -v aws >/dev/null; then
  aws s3 cp "$DB_FILE" "$BACKUP_S3_URI/" ${BACKUP_S3_ENDPOINT:+--endpoint-url "$BACKUP_S3_ENDPOINT"}
  aws s3 cp "$MEDIA_FILE" "$BACKUP_S3_URI/" ${BACKUP_S3_ENDPOINT:+--endpoint-url "$BACKUP_S3_ENDPOINT"}
fi
# Conserva 14 días en el servidor
find "$DEST" -name 'osfin-*.enc' -mtime +14 -delete
