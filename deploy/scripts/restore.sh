#!/bin/sh
# Restore an encrypted backup into a NEW scratch database (default avx_restore_check). It never touches the live database.
#   sh scripts/restore.sh /opt/agentvision/backups/daily/agentvision-XXXX.dump.enc [scratch_db]
# To really recover production: restore into the scratch db, inspect it, then switch databases deliberately by hand.
set -eu
FILE="${1:?usage: restore.sh <backup.dump.enc> [scratch_db]}"
TARGET="${2:-avx_restore_check}"
PASS="${BACKUP_PASSPHRASE_FILE:?set BACKUP_PASSPHRASE_FILE}"
COMPOSE="${COMPOSE:-docker compose --env-file .env.production}"
if [ "$TARGET" = "agentvision" ]; then echo "refusing to restore over the live database" >&2; exit 2; fi
case "$TARGET" in *[!a-z0-9_]*) echo "invalid database name" >&2; exit 2;; esac
$COMPOSE exec -T db psql -U postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $TARGET"
openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$PASS" -in "$FILE" \
  | $COMPOSE exec -T db pg_restore -U postgres -d "$TARGET" --no-owner --no-password
$COMPOSE exec -T db psql -U postgres -d "$TARGET" -c "SELECT count(*) AS documents FROM rag_documents" || true
echo "restored into $TARGET. Drop it when done: DROP DATABASE $TARGET"
