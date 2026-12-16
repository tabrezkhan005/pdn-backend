# Architecture Decisions

This document records key architectural decisions for the Perin Devi Natyalayam project.

## Repository layout

This repository is the Django REST API only. The website lives in `pdnsite`; the mobile app lives in `pdnkuchipudi`.

- Django / DRF application code at the repo root (`manage.py`, `apps/`, `config/`)
- **infra/** — backup restore helpers
- **docs/** — Architecture, deployment, and runbook documentation
  - `PERMISSIONS.md`: Details the role-based access control and queryset scoping.
  - `API.md`: Details endpoints and authentication flow.

The API, website, and mobile app are separate deployable units. In production they live on sibling hosts (e.g. `www.pdn.example.com` and `api.pdn.example.com`).

## Technology choices

| Layer        | Technology                | Rationale                                       |
| ------------ | ------------------------- | ----------------------------------------------- |
| Frontend     | Next.js 16 (App Router)   | Server components, ISR, excellent DX            |
| Styling      | Tailwind CSS v4           | Already configured in the starter project       |
| Backend      | Django 5.1 + DRF (Python 3.12) | Mature, batteries-included, strong admin   |
| Runtime      | Python 3.12 / Node 20     | Canonical in CI, Docker, and Railway            |
| Database     | PostgreSQL 16             | ACID, JSON support, excellent Django integration |
| Cache/Broker | Redis                     | Celery broker + general caching                 |
| Task queue   | Celery + django-celery-beat | Reliable async tasks and periodic scheduling   |
| API docs     | drf-spectacular (OpenAPI) | Auto-generated schema, Swagger UI               |
| Auth         | Session cookies (website) + JWT (mobile) | One API, two clients; website keeps CSRF cookies, the app uses bearer tokens |

## Money convention

**All monetary amounts are stored as integer paise (1/100 of INR), never as floats.**

- `amount_paise = 50000` means ₹500.00
- Display formatting is a presentation concern handled in serializers and the frontend.
- This avoids floating-point precision errors in calculations.

## Timezone convention

- **Storage**: All datetimes are stored in UTC (`USE_TZ = True`).
- **Display**: `TIME_ZONE = 'Asia/Kolkata'` for admin and default rendering.
- **Frontend**: Receives UTC from the API and formats to the user's locale.

## Authentication

- **Website:** session authentication with secure, HTTP-only, same-site cookies and CSRF.
- **Mobile app:** JWT access/refresh tokens (`/api/v1/auth/token/`). Refresh tokens rotate and the previous token is blacklisted.
- CORS and CSRF trusted origins configured via environment variables for browser clients. Native apps send `Authorization: Bearer` and do not rely on cookies.
- Role-based access (ADMIN, STAFF, STUDENT, GUARDIAN) is enforced from `user.role`.

## UUID primary keys

All models use UUID primary keys for security (non-enumerable) and distributed-system friendliness.

## Soft delete pattern

A `SoftDeleteModel` mixin provides `is_deleted` and `deleted_at` fields with a custom manager that filters out soft-deleted records by default. Hard-delete is still possible via `hard_delete()`.

## File storage

- **Development**: Local filesystem (`MEDIA_ROOT`).
- **Production**: S3-compatible storage via `django-storages` and `boto3`, configured with environment variables.

## API versioning

APIs are versioned under `/api/v1/`. Breaking changes will increment the version number.

Canonical mounts: `/api/v1/academics/`, `/api/v1/content/`, `/api/v1/communications/`,
`/api/v1/payments/`, plus accounts and attendance under `/api/v1/`.
Unversioned `/api/academics|content|communications/` paths are temporary aliases for one release.
Legacy `/api/certificates/verify/?code=` aliases onto `academics.Certificate.verification_token`.

## Hardening decisions (2026-11-29)

Recorded for the `hardening` branch work. These override any conflicting older notes.

1. **Attendance marking:** Only the teacher of the batch (`STAFF` with that batch assignment) and `ADMIN` may mark attendance (`bulk_mark`). Guardians and students never mark attendance via those roles.
2. **Payment orders:** Only the guardian of the student (own children), the student for themselves, and `ADMIN` may create online payment orders. Staff with `can_record_payments` may record **offline** payments only. Teachers otherwise see no fee data.
3. **Certificates:** `academics.Certificate` is the single certificate model (number, verification_token, ISSUED/REVOKED). The standalone `certificates` app has been removed; legacy codes verify via `verification_token`.
4. **WhatsApp:** Meta WhatsApp Cloud API is the only WhatsApp provider (not Twilio).
5. **Production safety:** Production settings must refuse to boot if fake payment/communications flags are on, or if required secrets are empty.
6. **Money:** Integer paise only; Razorpay webhooks are the source of truth for online capture; browser confirm never marks paid.
7. **Messaging:** All outbound sends go through `notify()`.
8. **Public endpoints:** No unnecessary PII (student names off by default on certificate verification).
9. **Runtime versions:** Python **3.12** and Node **20** are the supported versions in CI, Docker, and Railway.
10. **Razorpay SDK:** Pin **razorpay==2.0.1** (not 1.4.1). 1.4.x requires `pkg_resources` (setuptools) and breaks on Python 3.12; 2.x uses the same `Client` / `utility.verify_webhook_signature` / `utility.verify_payment_signature` APIs with an HMAC fallback in `fees/gateways.py` for tests.
11. **API authorization:** Role (`user.role`) is authoritative. Django `is_staff` / DRF `IsAdminUser` must not gate portal APIs. Central classes live in `apps.accounts.permissions`.
12. **Public certificate verify:** Student names omitted unless `CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME` is explicitly enabled (default off). Unknown tokens return the same envelope as invalid ones; responses send `X-Robots-Tag: noindex, nofollow`.
13. **Money integrity:** `SoftDeleteModel.delete()` (and queryset delete) soft-deletes. Ledger FKs use `PROTECT`. `Receipt.payment` is OneToOne. Webhook `PaymentEvent` uniqueness is enforced inside the transaction; Celery/notify use `on_commit`. Daily reconciliation records missed captures via the same capture path.
14. **Configuration:** All provider secrets/flags are declared via django-environ on `settings`. Production never auto-loads `.env` (process env only). Boot refuses empty required secrets or `USE_FAKE_*` true. Webhooks return 503 when their secrets are empty. Email uses django-anymail (Amazon SES) with webhook at `/api/v1/communications/anymail/` (unversioned alias kept for one release).
15. **Analytics:** `apps.analytics` is an empty Phase 6 stub kept in `INSTALLED_APPS`; no models or API yet.
16. **Beat / ops:** Celery beat runs as a single Railway service. Periodic money tasks (`generate_recurring_invoices`, `apply_late_fees_task`, `run_daily_reconciliation_task`) acquire Redis locks (`pdn:lock:fees:*`) so a duplicate beat cannot double-apply. Liveness is `/health/` (DB+Redis); Celery readiness is `/health/celery/` (worker heartbeat).
