#!/bin/sh
# Encrypted logical backup of the agentvision database with rotation (7 daily + 4 weekly). Run from deploy/ via cron:
#   17 3 * * *  cd /opt/agentvision/deploy && BACKUP_PASSPHRASE_FILE=/opt/agentvision/.backup-pass sh scripts/backup.sh
# Dumps hold document text and embeddings: they are encrypted (AES-256, openssl) before touching disk.
set -eu
DIR="${BACKUP_DIR:-/opt/agentvision/backups}"
PASS="${BACKUP_PASSPHRASE_FILE:?set BACKUP_PASSPHRASE_FILE (file holding the passphrase, chmod 600)}"
COMPOSE="${COMPOSE:-docker compose --env-file .env.production}"
mkdir -p "$DIR/daily" "$DIR/weekly"; umask 077
stamp=$(date -u +%Y%m%d-%H%M%S)
out="$DIR/daily/agentvision-$stamp.dump.enc"
# A pipeline reports only the status of openssl, so a failed or cut-off pg_dump leaves a marker file instead.
{ $COMPOSE exec -T db pg_dump -U postgres -d agentvision -Fc --no-password || : > "$out.failed"; } \
  | openssl enc -aes-256-cbc -pbkdf2 -salt -pass "file:$PASS" -out "$out.partial"
if [ -e "$out.failed" ] || [ ! -s "$out.partial" ]; then
  echo "backup failed: pg_dump error or empty output" >&2; rm -f "$out.partial" "$out.failed"; exit 1
fi
mv "$out.partial" "$out"
# Verify: decrypt and check the custom-format magic header.
[ "$(openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$PASS" -in "$out" | head -c 5)" = "PGDMP" ] || { echo "backup verification failed" >&2; exit 1; }
if [ "$(date -u +%u)" = "7" ]; then cp "$out" "$DIR/weekly/"; fi
ls -1t "$DIR"/daily/*.enc  2>/dev/null | tail -n +8 | xargs -r rm --
ls -1t "$DIR"/weekly/*.enc 2>/dev/null | tail -n +5 | xargs -r rm --
echo "backup ok: $out ($(wc -c < "$out") bytes)"
# Off-box copy (recommended; survives loss of the instance): set BACKUP_S3_URI=s3://bucket/prefix and give the instance
# AWS credentials limited to that bucket.
if [ -n "${BACKUP_S3_URI:-}" ]; then aws s3 cp "$out" "$BACKUP_S3_URI/" --sse AES256; fi
