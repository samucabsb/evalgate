#!/usr/bin/env bash
set -euo pipefail

# Automated PostgreSQL 17 logical backup/restore drill (runs in CI postgres-integration).
# Uses postgres:17-alpine to match the server major version deterministically.

DB_HOST="${DB_HOST:-127.0.0.1}"
DB_PORT="${DB_PORT:-5432}"
DB_USER="${DB_USER:-evalgate}"
DB_PASSWORD="${DB_PASSWORD:-evalgate}"
SOURCE_DB="${SOURCE_DB:-evalgate_test}"
RESTORE_DB="${RESTORE_DB:-evalgate_restore_drill}"
PG_IMAGE="${PG_IMAGE:-postgres:17-alpine}"

WORK_DIR="$(mktemp -d)"
DUMP_FILE="${WORK_DIR}/evalgate-drill.dump"
SHA_FILE="${DUMP_FILE}.sha256"

cleanup() {
  docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" "${PG_IMAGE}" \
    psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d postgres \
    -v ON_ERROR_STOP=1 \
    -c "DROP DATABASE IF EXISTS ${RESTORE_DB} WITH (FORCE);" >/dev/null 2>&1 || true
  docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" "${PG_IMAGE}" \
    psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${SOURCE_DB}" \
    -v ON_ERROR_STOP=1 \
    -c "DELETE FROM organizations WHERE slug = 'drill-org';" >/dev/null 2>&1 || true
  rm -rf "${WORK_DIR}"
}
trap cleanup EXIT

echo "1) Seeding synthetic organization in ${SOURCE_DB}..."
docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" "${PG_IMAGE}" \
  psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${SOURCE_DB}" \
  -v ON_ERROR_STOP=1 \
  -c "INSERT INTO organizations (id, slug, name, created_at) VALUES (gen_random_uuid(), 'drill-org', 'Drill Org', NOW()) ON CONFLICT (slug) DO NOTHING;"

echo "2) Running pg_dump (custom format) and computing SHA-256..."
docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" -v "${WORK_DIR}:/backup" "${PG_IMAGE}" \
  pg_dump --format=custom --no-owner --no-privileges \
  -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${SOURCE_DB}" \
  -f /backup/evalgate-drill.dump

sha256sum "${DUMP_FILE}" > "${SHA_FILE}"
sha256sum -c "${SHA_FILE}"

echo "3) Creating clean target database ${RESTORE_DB} and restoring..."
docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" "${PG_IMAGE}" \
  psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d postgres \
  -v ON_ERROR_STOP=1 \
  -c "DROP DATABASE IF EXISTS ${RESTORE_DB} WITH (FORCE);" \
  -c "CREATE DATABASE ${RESTORE_DB};"

docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" -v "${WORK_DIR}:/backup:ro" "${PG_IMAGE}" \
  pg_restore --no-owner --no-privileges --exit-on-error \
  -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${RESTORE_DB}" \
  /backup/evalgate-drill.dump

echo "4) Verifying restored row count and Alembic revision..."
ROW_COUNT="$(docker run --rm --network host -e PGPASSWORD="${DB_PASSWORD}" "${PG_IMAGE}" \
  psql -h "${DB_HOST}" -p "${DB_PORT}" -U "${DB_USER}" -d "${RESTORE_DB}" \
  -tAc "SELECT count(*) FROM organizations WHERE slug = 'drill-org';")"
test "${ROW_COUNT}" = "1"

RESTORED_REV="$(EVALGATE_DATABASE_URL="postgresql+psycopg://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${RESTORE_DB}" uv run alembic current | awk '{print $1}' | head -n 1)"
HEAD_REV="$(uv run alembic heads | awk '{print $1}' | head -n 1)"
test -n "${RESTORED_REV}"
test "${RESTORED_REV}" = "${HEAD_REV}"

echo "OK: Backup/restore drill passed (row_count=${ROW_COUNT}, alembic=${RESTORED_REV})."
