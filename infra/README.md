# infra/

Ops helpers for the PDN API.

| Path | Purpose |
| --- | --- |
| `restore_backup.sh` | Restore a gzipped `pg_dump` (local file or `s3://`) into `TARGET_DATABASE_URL` |

The application Dockerfile lives at the repository root. See `docs/RUNBOOK.md` for backup/restore procedures.
