# API Documentation Notes

One `/api/v1/` surface serves both clients. OpenAPI lives at `/api/schema/` (Swagger UI at `/api/docs/`). The committed contract is `schema.yml`.

## Clients

| Client | Base URL | Auth |
| --- | --- | --- |
| Website (`pdnsite`) | `/api` via Next rewrite, or `https://<api-host>/api` | Session cookie + CSRF |
| Mobile app (`pdnkuchipudi`) | `https://<api-host>/api/v1` | `Authorization: Bearer <access>` |

Set website `BACKEND_URL` to the API origin. Set the Flutter release build with `--dart-define=API_BASE=https://<api-host>/api/v1`.

## Authentication — website
- **Base Path**: `/api/v1/auth/`
- **Method**: Session/Cookie based with CSRF tokens.
- **Endpoints**:
  - `GET /csrf/`: Fetches the CSRF token. Required before `POST` actions if not already set.
  - `POST /login/`: Username and password login. Phone number and OTP login are not supported.
  - `POST /password/forgot/`: Accepts `{username}` (email also works). Always returns the same success message. If the account has a real email, a reset link is mailed. Placeholder addresses (`@pdn.local`, `@demo.pdn.test`) are skipped; a student's reset then goes to the guardian email when that address is real.
  - `POST /password/reset/`: Accepts `{uid, token, password}` from the email link and sets the new password.
  - `GET /me/`: Returns current logged-in user profile and role.
  - `POST /logout/`: Destroys the session.

## Authentication — mobile app
- **Method**: JWT bearer tokens. Access tokens last 30 minutes; refresh tokens last 30 days, rotate, and blacklist the previous refresh token.
- **Endpoints**:
  - `POST /api/v1/auth/token/`: Username/password login. Returns `{access, refresh, user}`. Phone number and OTP login are not supported.
  - `POST /api/v1/auth/password/forgot/` and `POST /api/v1/auth/password/reset/`: same email reset flow as the website.
  - `POST /api/v1/auth/token/refresh/`: Exchange a refresh token for a new pair.
  - `POST /api/v1/auth/token/logout/`: Blacklist the refresh token.
  - `GET /api/v1/auth/me/`: Current user; send the access token.

Do not mix cookie CSRF flows with bearer tokens on the same client.

## Mobile-shaped reads
- `GET /api/v1/mobile/attendance/records/`
- `GET /api/v1/mobile/receipts/`
- `GET /api/v1/mobile/sessions/today/`
- `GET /api/v1/mobile/branches/summary/` (admin)
- `GET /api/v1/content/resources/`
- `POST/DELETE /api/v1/communications/devices/` — register or remove an FCM Firebase Installation ID (stored in `token`)
- `GET /api/v1/communications/notifications/` — in-app inbox
- `GET /api/v1/academics/certificates/` — certificates in the caller's scope
- `POST /api/v1/ops/students/{id}/photo/` — admin student photo upload
- `GET/POST /api/v1/ops/resources/` — study material
- `POST /api/v1/ops/batches/{id}/generate-sessions/` — generate class sessions

## Attendance & Sessions
- **Base Path**: `/api/v1/attendance/`
- **Endpoints**:
  - `GET /sessions/`: Lists active sessions scoped to the user (e.g., today's classes for a teacher).
  - `GET /sessions/{id}/roster/`: Returns the enrolled student list and their current attendance status.
  - `POST /sessions/{id}/bulk_mark/`: Teacher endpoint to save the roster. Requires `attendances` list payload.
  - `POST /sessions/{id}/join/`: Student endpoint to join a live online class. Returns the `meeting_url`.
  - `GET /summary/?student_id=UUID`: Returns percentage, present, late, absent, and excused counts.
  
## Leave Requests
- **Base Path**: `/api/v1/attendance/leaves/`
- **Endpoints**:
  - `GET /`, `POST /`: List or create leave requests.
  - `POST /{id}/approve/`: Staff/Admin approval action. Auto-marks overlapping sessions as `EXCUSED`.
  - `POST /{id}/reject/`: Rejects a request.

## Public content (`/api/v1/content/`)

Read-only AllowAny endpoints. Unpublished / consent-blocked media never appear (defense in depth).

| Endpoint | Notes |
| --- | --- |
| `GET /pages/`, `GET /pages/{slug}/` | Published CMS pages |
| `GET /events/`, `GET /events/{slug}/` | Published events; cover image requires consent + `alt_text` when present |
| `GET /gallery/` | Published + consent-safe items. Query: `?category=<slug>&event=<event-slug>&page=` |
| `GET /gallery-categories/` | Active categories for filters |
| `GET /testimonials/` | Public fields only: `display_name` (never `student_name`) |

Gallery/event/testimonial responses expose only listed public fields. Image URLs are the stored original (no server-side variants); use `next/image` on the frontend. Uploads strip EXIF/GPS and enforce size/dimension limits.

## Public academics (`/api/v1/academics/`)

| Endpoint | Notes |
| --- | --- |
| `GET /courses/`, `GET /courses/{slug}/` | Includes `levels`, `age_group_*`, `fee_overview`, deprecated `monthly_fee`, `schedule_overview` (no enrollee counts / no teacher PII) |
| `GET /branches/`, `GET /branches/{slug}/` | Includes nested `faculty` (`id`, `name`, `role`, `image`, `bio_short`) |
| `GET /faculty/`, `GET /faculty/{id}/` | Includes `branches` and `bio_short` (not full `bio`) |

`fee_overview` is editorial display text — **not** linked to `FeePlan` / billing. Prefer it over `monthly_fee` (scheduled for removal after FE migrates).

## Public communications forms

| Endpoint | Method | Notes |
| --- | --- | --- |
| `/api/v1/communications/enquiries/` | POST | Admission enquiry. Requires `consent_given: true`. Honeypot `website`. Throttle scope `enquiry`. |
| `/api/v1/communications/contact/` | POST | Contact form. Same consent + honeypot. Throttle `contact`. |
| `/api/v1/communications/demo-bookings/` | POST | Demo class request. Consent + honeypot; `preferred_date` future and ≤ 60 days. Always creates `REQUESTED` (never auto-confirms). Response `{id, status}` only. Throttle `demo_booking` (5/hour). Create-only — no public list/detail. |

Consent metadata (`consent_ip_hash`, versions, timestamps) is set server-side. Raw IP is never stored (HMAC with `IP_HASH_KEY`).

## Scoping & Error Handling
All API endpoints rely on robust queryset scoping. Accessing an ID that exists but belongs to a different tenant will safely return `404 Not Found` to prevent enumeration attacks. Login is username and password only.
