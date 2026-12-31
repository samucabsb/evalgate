# Runbook: PostgreSQL Backup & Restore

## Scope
Applies to EvalGate's multi-tenant PostgreSQL 17 database (`organizations`, `users`, `memberships`, `sessions`, `api_keys`, `projects`, `eval_datasets`, `eval_runs`, `metric_snapshots`, `outbox_jobs`, `eval_traces`, `webhook_endpoints`, `webhook_deliveries`).

## Backup (Logical Dump)
```bash
export BACKUP_FILE="evalgate-$(date -u +%Y%m%dT%H%M%SZ).dump"
pg_dump --format=custom --no-owner --no-privileges \
  "${EVALGATE_DATABASE_URL}" > "${BACKUP_FILE}"
sha256sum "${BACKUP_FILE}" > "${BACKUP_FILE}.sha256"
```

Verify the checksum immediately before storing encrypted in object storage:
```bash
sha256sum -c "${BACKUP_FILE}.sha256"
```

## Restore (Into Clean Target Database)
1. Verify integrity:
   ```bash
   sha256sum -c "${BACKUP_FILE}.sha256"
   ```
2. Restore into an isolated target database first (never overwrite production directly without verification):
   ```bash
   pg_restore --no-owner --no-privileges --exit-on-error \
     --dbname="${RESTORE_DATABASE_URL}" "${BACKUP_FILE}"
   ```
3. Verify schema revision and core row counts:
   ```bash
   EVALGATE_DATABASE_URL="${RESTORE_DATABASE_URL}" uv run alembic current
   psql "${RESTORE_DATABASE_URL}" -c "\dt" -c "SELECT count(*) FROM eval_runs;"
   ```
4. Cut over `EVALGATE_DATABASE_URL` only after `/health/ready` returns `200` against the restored database.

## Drill Cadence
An automated PostgreSQL 17 backup/restore drill runs in CI (`postgres-integration`) via [scripts/drill_backup_restore.sh](../../scripts/drill_backup_restore.sh) (`pg_dump` -> SHA-256 verify -> `pg_restore` into clean database -> row count + `alembic current == head` check -> cleanup). A live staging drill against Cloud Run's PostgreSQL instance remains on the [release checklist](../release-checklist.md) prior to production traffic.
