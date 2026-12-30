#!/usr/bin/env bash
set -Eeuo pipefail

DATABASE="BoostConvert"
BACKUPS="/root/backups-boostconvert/diario"
KEEP=30

umask 077
log() { printf '[%(%F %T)T] %s\n' -1 "$*"; }

FILE="$BACKUPS/$(date +%Y%m%d-%H%M%S).dump"
trap 'log "ERRO: o backup não foi feito"; rm -f "$FILE.partial"' ERR

install -d -m 700 "$BACKUPS"
cd /
sudo -u postgres pg_dump -Fc "$DATABASE" > "$FILE.partial"
pg_restore --list "$FILE.partial" | grep "TABLE DATA public usuarios" > /dev/null
mv "$FILE.partial" "$FILE"

ls -1t "$BACKUPS"/*.dump | tail -n +$((KEEP + 1)) | xargs -r rm -f
log "ok: $FILE ($(du -h "$FILE" | cut -f1))"
