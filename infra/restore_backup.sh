#!/usr/bin/env bash
# Restore a gzipped pg_dump into a target Postgres database.
#
# Usage:
#   ./infra/restore_backup.sh s3://bucket/postgres/pdn-YYYYMMDD.sql.gz
#   ./infra/restore_backup.sh ./pdn-YYYYMMDD.sql.gz
#
# Required env:
#   TARGET_DATABASE_URL  — destination Postgres URL (NOT production unless intentional)
# Optional:
#   AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY / AWS_DEFAULT_REGION
#   BACKUP_S3_ENDPOINT   — for S3-compatible providers (Railway/MinIO/R2)

set -euo pipefail

SRC="${1:-}"
if [ -z "$SRC" ]; then
  echo "Usage: $0 <s3://bucket/key.sql.gz|local.sql.gz>" >&2
  exit 1
fi

if [ -z "${TARGET_DATABASE_URL:-}" ]; then
  echo "TARGET_DATABASE_URL is required" >&2
  exit 1
fi

TMP="$(mktemp -t pdn-restore-XXXXXX.sql.gz)"
trap 'rm -f "$TMP"' EXIT

if [[ "$SRC" == s3://* ]]; then
  ENDPOINT_ARGS=()
  if [ -n "${BACKUP_S3_ENDPOINT:-}" ]; then
    ENDPOINT_ARGS+=(--endpoint-url "$BACKUP_S3_ENDPOINT")
  fi
  aws "${ENDPOINT_ARGS[@]}" s3 cp "$SRC" "$TMP"
else
  cp "$SRC" "$TMP"
fi

echo "Restoring into TARGET_DATABASE_URL (destructive on existing schema objects)..."
# Prefer clean restore into an empty DB. Dropping public schema is intentional.
psql "$TARGET_DATABASE_URL" -v ON_ERROR_STOP=1 <<'SQL'
DROP SCHEMA IF EXISTS public CASCADE;
CREATE SCHEMA public;
GRANT ALL ON SCHEMA public TO CURRENT_USER;
SQL

gzip -dc "$TMP" | psql "$TARGET_DATABASE_URL" -v ON_ERROR_STOP=1
echo "Restore complete. Run migrations only if the dump predates current code."
