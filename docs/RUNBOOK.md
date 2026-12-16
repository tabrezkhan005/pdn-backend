# Operations Runbook

Procedures for Perin Devi Natyalayam production. Pair with [DEPLOYMENT.md](./DEPLOYMENT.md) and [ARCHITECTURE.md](./ARCHITECTURE.md).

## Restore a backup

1. Download a dump (`s3://…/postgres/pdn-*.sql.gz`) or use a local file.
2. Point `TARGET_DATABASE_URL` at an **empty** staging database (never improvise against live without a freeze window).
3. Run:

```bash
chmod +x infra/restore_backup.sh
TARGET_DATABASE_URL='postgres://…' ./infra/restore_backup.sh s3://bucket/postgres/pdn-YYYYMMDDTHHMMSSZ.sql.gz
```

4. Verify `/health/` on a staging API pointed at the restored DB.
5. For production cutover: maintenance window → restore → smoke (login, invoice list, webhook dry-run).

Nightly dumps: GitHub Action `Nightly Postgres Backup` (`workflow_dispatch`; uncomment schedule when `BACKUP_*` secrets exist).

## Rotate secrets

| Secret | Steps |
| --- | --- |
| `DJANGO_SECRET_KEY` | Generate ≥50 random chars → set on API/worker/beat → restart all three → users re-login. |
| `IP_HASH_KEY` | Generate a **new dedicated** ≥32-char secret (**never** reuse `DJANGO_SECRET_KEY`) → set on API/worker/beat → restart. New enquiry/contact submissions get new HMAC digests; old `consent_ip_hash` values remain opaque and incomparable. |
| `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` / `RAZORPAY_WEBHOOK_SECRET` | Create new keys in Razorpay → update env + webhook secret → restart API/worker → update frontend `NEXT_PUBLIC_RAZORPAY_KEY_ID` → redeploy frontend. |
| `WHATSAPP_VERIFY_TOKEN` / `WHATSAPP_APP_SECRET` / token | Rotate in Meta app → update env → restart → re-verify webhook URL. |
| `ANYMAIL_WEBHOOK_SECRET` / AWS SES keys | Rotate in AWS + anymail → update env → restart → confirm SNS subscription. |
| `BACKUP_S3_*` | Rotate object-store keys → update GitHub Actions secrets. |

After each rotation, hit `/health/` and send one fake/test provider event in staging first.

## Guardian withdraws photo/name consent

1. Identify the gallery item / event cover / testimonial in Django admin (use `docs/consent_unpublish_stage1.csv` IDs if migrating legacy rows).
2. Admin action **Unpublish (audit-logged)** or clear **Published** and save (AuditLog `*.unpublished`). Optionally clear **Consent confirmed** and note the withdrawal in **Consent note**.
3. Do **not** delete the row unless policy requires — keep the audit trail; unpublish is enough for the public API.
4. Wait for frontend ISR (~60s) or purge:
   - Next.js: revalidate the gallery/events/testimonials paths (or redeploy / `revalidatePath` if you have an on-demand hook).
   - CDN (if any in front of `/media/` or the site): purge the image URL and the HTML pages that embedded it.
5. Confirm the image is gone:
   - `GET /api/v1/content/gallery/` (and event/testimonial endpoints) must **not** return the item id.
   - Open the former public page URL and hard-refresh; image URL should 404 or no longer be referenced.
6. If the file must be removed from storage too: delete the image field in admin after unpublish, then purge CDN for that object key.

## Investigate a failed or missing payment

1. Locate `Payment` by `razorpay_order_id` / `razorpay_payment_id` in admin.
2. Check `PaymentEvent` rows for that payment (webhook received? processed?).
3. In Razorpay dashboard confirm capture status and amount (paise).
4. If gateway captured but local status is not: do **not** manually mark paid — use reconciliation (`POST /api/v1/payments/reconciliation/` as admin, or wait for the 03:15 IST beat task).
5. Browser `orders/confirm` only verifies signature; webhooks remain source of truth.

## Replay a webhook safely

1. Prefer Razorpay/Meta “resend” from the provider dashboard (same event id → idempotent `PaymentEvent` / message handlers).
2. If crafting a replay: include original signature headers; never forge in production.
3. Confirm no double allocation: `Allocation` / `Receipt` OneToOne and webhook uniqueness should no-op duplicates.

## Handle a refund

1. Admin only: `POST /api/v1/payments/{id}/refund/` with `idempotency_key` and `amount_paise`.
2. Confirm gateway refund id on `Refund` and payment `refunded_paise`.
3. Notify guardian via normal message path if templates are active.

## Month-end reconciliation

1. Ensure beat ran `daily-payment-reconciliation` (or trigger admin reconciliation for the date range).
2. Review `ReconciliationReport` (matched / missing_here / recorded_missed_count).
3. Investigate any `missing_here` against Razorpay settlements.
4. Export fee statements for guardians as needed (`/api/v1/payments/statements/`).

## Stuck message sends

1. Find `Message` rows in `QUEUED`/`SENDING` older than SLA.
2. Check Celery worker logs and Redis broker depth.
3. Confirm `USE_FAKE_COMMUNICATIONS=false` and provider credentials in production.
4. Re-queue only via `notify()` / task retry — do not invent provider message ids.
5. Check `SuppressionEntry` if WhatsApp/email reports permanent failures.

## Paused WhatsApp template

1. Meta may set template to paused — reflected in `MessageTemplate.approval_status`.
2. Pause outbound for that `key` until Meta re-approves (`PAUSED` / not `APPROVED`).
3. Update body only through Meta + local `MessageTemplate` sync; never send unapproved names.
4. Demo confirm (`demo_booking_confirmed`): WhatsApp stays **DRAFT** until Meta approval; guardians still get **email** via `notify()`. Suppressed WA messages use `error_detail=template not approved`.

## Enquiry / contact retention

- Settings: `ENQUIRY_RETENTION_DAYS` / `CONTACT_RETENTION_DAYS` (default 365). Applies to **unconverted** enquiries (`status != ENROLLED`) and contact messages only.
- Dry-run (safe): `python manage.py purge_enquiries --dry-run`
- Execute anonymisation (ops decision only): `python manage.py purge_enquiries --execute`
- Celery beat runs a **weekly dry-run** by default; never flip to execute without an explicit ops change.
- Admitted student PII lives on student/guardian records — not cleared by enquiry retention.

## Revoke a certificate

1. Admin: set `academics.Certificate.status=REVOKED` and `revoked_reason` (admin UI or `revoke_certificate()` service).
2. Public verify (`/api/v1/academics/certificates/{id}/verify/`) returns `status=REVOKED` without student name by default.
3. Audit log should show `CERTIFICATE_REVOKED`.

## Provider outages

| Provider | Symptom | Mitigation |
| --- | --- | --- |
| Razorpay | Checkouts fail / webhooks delay | Disable new orders if prolonged; reconcile when back. |
| Meta WhatsApp | Sends fail / 5xx | Messages stay queued/failed; retry after outage; watch rate limits. |
| SES / anymail | Email bounce webhook gap | Check anymail inbound URL + SNS; transactional WhatsApp still works. |
| Redis | Celery/`/health/` fail | API may limp; do not run beat/worker without Redis; restore Redis first. |
| Postgres | `/health/` 503 | Fail closed; restore from backup per above. |

## Beat discipline

- **One** Celery beat Railway service (`replicas=1`). Start:  
  `celery -A config beat --loglevel=info --scheduler django_celery_beat.schedulers:DatabaseScheduler`
- Scheduled money tasks take Redis locks (`pdn:lock:fees:*`) so a mistaken second beat cannot double-apply fees/reconciliation.
- Liveness: `GET /health/` (DB + Redis). Celery readiness: `GET /health/celery/` (worker heartbeat every 2 minutes).
