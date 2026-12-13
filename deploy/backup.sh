#!/usr/bin/env bash
# Database backup, run every night by cron (set up by deploy/harden.sh). Keeps the last 14 days.
#   Restore:  gunzip -c /root/backups/nazoratchi-DATE.sql.gz | docker compose exec -T db psql -U nazoratchi nazoratchi
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-/root/backups}"
KEEP_DAYS="${KEEP_DAYS:-14}"

cd "$APP_DIR"
user=$(grep -E '^POSTGRES_USER=' .env | cut -d= -f2- || true)
db=$(grep -E '^POSTGRES_DB=' .env | cut -d= -f2- || true)
install -d -m 700 "$BACKUP_DIR"
out="$BACKUP_DIR/nazoratchi-$(date +%F).sql.gz"
docker compose exec -T db pg_dump -U "${user:-nazoratchi}" "${db:-nazoratchi}" | gzip > "$out.part"
mv "$out.part" "$out"
find "$BACKUP_DIR" -name 'nazoratchi-*.sql.gz' -mtime +"$KEEP_DAYS" -delete
echo "$(date '+%F %T') backup saved: $out ($(du -h "$out" | cut -f1))"
