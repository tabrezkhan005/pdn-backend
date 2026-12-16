# Permissions & Role Matrix

Generated for the hardening branch from the live URL conf and role-based checks.
Automated enforcement: `tests/test_permissions_matrix.py`.

## Roles

| Role key | Meaning |
| --- | --- |
| `admin` | `user.role == ADMIN` (Django `is_staff` is irrelevant) |
| `teacher` | STAFF who is the teacher of the relevant batch |
| `other_teacher` | STAFF of another batch |
| `guardian` | GUARDIAN linked to the student |
| `other_guardian` | GUARDIAN of a different student |
| `student` | STUDENT with login for themselves |
| `anonymous` | Unauthenticated |

Expected codes: `200`/`201` success, `400` validation, `401`/`403` denied, `404` not in scope / hidden.

## Matrix (security-critical endpoints)

| Endpoint | Method | admin | teacher | other_teacher | guardian | other_guardian | student | anonymous |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `/api/v1/attendance/sessions/{id}/bulk_mark/` | POST | 200 | 200 | 404 | 403 | 403 | 403 | 401/403 |
| `/api/v1/payments/orders/` | POST | 200 | 403 | 403 | 200 | 403 | 200* | 401/403 |
| `/api/v1/payments/orders/confirm/` | POST | 200 | 404 | 404 | 200 | 404 | 200* | 401/403 |
| `/api/v1/payments/invoices/` | GET | 200 | 200† | 200† | 200 | 200‡ | 200 | 401/403 |
| `/api/v1/academics/certificates/issue/` | POST | 201 | 403 | 403 | 403 | 403 | 403 | 401/403 |
| `/api/v1/communications/broadcasts/` | GET | 200 | 403 | 403 | 403 | 403 | 403 | 401/403 |
| `/api/v1/academics/certificates/{id}/verify/` | GET | 200 | 200 | 200 | 200 | 200 | 200 | 200 |
| `/api/v1/communications/enquiries/` | POST | 201 | 201 | 201 | 201 | 201 | 201 | 201§ |
| `/api/v1/communications/contact/` | POST | 201 | 201 | 201 | 201 | 201 | 201 | 201§ |
| `/api/v1/communications/demo-bookings/` | POST | 201 | 201 | 201 | 201 | 201 | 201 | 201¶ |
| `/api/v1/content/gallery/` | GET | 200 | 200 | 200 | 200 | 200 | 200 | 200 |
| `/api/v1/attendance/sessions/` | GET | 200 | 200 | 200 | 200 | 200 | 200 | 401/403 |
| `/api/v1/attendance/leaves/` | GET | 200 | 200 | 200 | 200 | 200 | 200 | 401/403 |
| `/api/v1/auth/me/` | GET | 200 | 200 | 200 | 200 | 200 | 200 | 401/403 |

\* Student may pay only for themselves when they have a login.  
† Teachers see invoice rows only when `StaffProfile.can_record_payments` (offline recording); otherwise empty 200.  
‡ Other guardian sees an empty list (scoped), not another family's invoices.  
§ Public forms: honeypot + dedicated per-IP throttle scopes `enquiry` / `contact`; require `consent_given: true`.  
¶ Demo bookings: same consent/honeypot; throttle scope `demo_booking`; create-only (no public GET of others' bookings).

## Access rules (summary)

1. **Attendance marking:** Only the teacher of the batch and ADMIN. Guardians and students never mark via those roles.
2. **Online payment orders:** Guardian of the invoice's student, the student themself, or ADMIN. Amount computed/validated server-side from invoice balances; `invoice_ids` required. Staff with `can_record_payments` may record **offline** payments only.
3. **confirm_order:** Payment must be in the caller's family/admin scope; otherwise **404**.
4. **Certificates / broadcasts:** `IsAdmin` (role), not Django `is_staff`.
5. **Public certificate verify:** No student name by default (`CERTIFICATE_PUBLIC_SHOW_STUDENT_NAME=False`); identical envelope for unknown tokens; `X-Robots-Tag: noindex, nofollow`.
6. **OTP:** Never stored in `Message.idempotency_key`, `variables`, events, or production logs.

## Enforcement

- Central classes: `apps.accounts.permissions` (`IsAdmin`, `IsAdminOrStaff`, helpers).
- Queryset scoping: `apps.accounts.scopes`.
- Matrix test parametrizes the rows above and fails CI on drift.
