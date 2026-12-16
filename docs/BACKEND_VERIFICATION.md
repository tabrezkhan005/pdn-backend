# Backend verification (STAGE 1) — `demo-ready`

**Date:** 2026-11-30  
**Stack:** Docker Compose · Postgres 16 · Redis 7 · `config.settings.local`  
**Commit basis:** after STAGE 1 fixes on `demo-ready`

## Summary checklist

| # | Item | Result |
| --- | --- | --- |
| 1 | Full backend suite + coverage (Postgres + Redis) | **PASS** — 176 passed, 0 failed, 0 skipped |
| 2 | Migration safety (scratch DB, seed, reverse/re-apply public-site migrations) | **PASS** |
| 3 | Public API leak check + locked field-list tests | **PASS** |
| 4 | Consent bypass (admin, shell/model, API, bulk admin) | **PASS** |
| 5 | EXIF strip on gallery / event / testimonial / faculty uploads | **PASS** |
| 6 | Money + auth smoke (webhook replay, broker down, permission matrix) | **PASS** |
| 7 | Production settings refuse fakes / empty secrets (incl. `IP_HASH_KEY`) | **PASS** |

Overall STAGE 1 backend: **PASS**. Frontend gates fail on known API drift (STAGE 2/3).

---

## 1. Full suite + coverage

```text
docker compose run --rm … pytest -q --cov=apps --cov-report=term-missing:skip-covered
→ 176 passed, 102 warnings in 35.35s
→ TOTAL coverage (apps): 87% (6276 stmts, 845 miss)
```

Also: `ruff check .` clean · `makemigrations --check` OK · `spectacular --validate` **0 errors** (12 pre-existing warnings).

### Coverage by app (from full `--cov=apps` run)

| App | Approx. cover | Notes |
| --- | --- | --- |
| `apps.content` | high (~85%+) | New verification tests; admin publish success path partially uncovered |
| `apps.communications` | ~75–85% | Fake clients / some task branches uncovered |
| `apps.fees` | ~80%+ | Gateway live paths / some tasks uncovered |
| `apps.academics` | mixed | `services_certificates` / `tasks` / session extend low |
| `apps.accounts` | ~70–90% | Serializer/OTP edge paths |
| `apps.attendance` | ~70–85% | Some view branches |

Exact per-file numbers are in the pytest-cov terminal output from this run (`TOTAL 87%`).

---

## 2. Migration safety

Scratch database: `pdn_stage1_scratch`.

1. Migrate all apps forward  
2. `python manage.py seed`  
3. Reverse public-site migrations: `communications` → 0005, `academics` → 0007, `content` → 0001  
4. Re-apply: `content` 0002, `academics` 0008, `communications` 0007  

**Before reverse (seeded):** gallery published 1 · event published 1 (no cover image) · testimonial published 1  

**After re-apply of `content.0002`:** gallery published **0** · event published **1** · testimonial published **0**

### Unpublished by consent re-apply (for school)

Written to [`docs/CONSENT_RECONFIRM_LIST.csv`](CONSENT_RECONFIRM_LIST.csv) (IDs + titles only; testimonial `title` blank by design — never write `student_name`):

| Model | Count | Notes |
| --- | --- | --- |
| GalleryItem | **1** | `Confirmed stage photo` |
| Testimonial | **1** | title blank |
| Event (cover) | **0** | Seed event has no image; stays publishable |

Script retained: `scripts/stage1_migration_safety.sh`.

---

## 3. Public API leak check

Anonymous GETs exercised; exact field sets asserted in `apps/content/test_public_api_verification.py`.

| Endpoint | Public fields (raw) |
| --- | --- |
| `/api/v1/content/pages/` | `content`, `id`, `slug`, `title` |
| `/api/v1/content/events/` | `alt_text`, `credit`, `description`, `end_date`, `id`, `image`, `location`, `slug`, `start_date`, `title` |
| `/api/v1/content/gallery/` | `alt_text`, `category`, `credit`, `description`, `display_order`, `event`, `id`, `image`, `title` |
| `/api/v1/content/gallery-categories/` | `display_order`, `id`, `name`, `slug` |
| `/api/v1/content/testimonials/` | `course_name`, `display_name`, `display_order`, `id`, `image`, `rating`, `text`, `video_url` |
| `/api/v1/academics/courses/` | includes `fee_overview`, deprecated `monthly_fee`, `levels`, `schedule_overview`, … |
| `/api/v1/academics/branches/` | includes school `phone`, `email`, `faculty`, … |
| `/api/v1/academics/faculty/` | `bio_short`, `branches`, `display_order`, `id`, `image`, `name`, `role` |
| Certificate verify (unknown id) | `certificate_number`, `certificate_type`, `issue_date`, `school_name`, `status`, `title` — **no** `student_name` when setting off |
| Enquiries / contact / demo-bookings GET | **405** (create-only) |

**Flagged / intentional:**

- Branch `phone` / `email` — school contact, not student/guardian PII.  
- Course `monthly_fee` — still public but deprecated; FE must use `fee_overview` (STAGE 3).  
- No `student_name`, `contains_minors`, consent notes, guardian/medical fields on content responses.  
- Unpublished / non-compliant gallery & testimonials never listed even if `is_published` forced in DB.

---

## 4. Consent bypass attempts

| Path | Result |
| --- | --- |
| Model / “shell” `save()` | `ValidationError` |
| Admin `save_model` | `ValidationError` |
| Public/API POST (anon + admin auth) | **405**; no row created |
| Bulk admin `publish_selected` | Refuses non-compliant; row stays unpublished |
| Forced `QuerySet.update(is_published=True)` | Still absent from public gallery |

Added safe bulk action `publish_selected` (refuses failing rows; audit-logs successes).

---

## 5. EXIF

GPS EXIF fixture uploaded through **gallery**, **event**, **testimonial**, and **faculty** `save()` paths — stored file has **no** GPS EXIF (`test_exif_stripped_on_all_image_upload_paths`).

---

## 6. Money + auth smoke

Re-run: `test_webhook_signature_and_idempotency`, `test_webhook_broker_down_still_captures`, full `tests/test_permissions_matrix.py`, `tests/test_production_boot.py` → **51 passed**.

- Webhook replay → one receipt / one event  
- Broker down → webhook still captures (no 500)  
- Teacher / other-family denied across matrix  

---

## 7. Settings safety

`validate_production_settings` rejects: fake payment flag, fake communications flag, empty provider secrets, empty/`SECRET_KEY`-equal `IP_HASH_KEY`, placeholder secret. Accepts valid config. Webhook endpoints return 503 when secrets empty.

---

## Fixes applied in STAGE 1

1. Locked `PUBLIC_PAGE_FIELDS` / `PUBLIC_GALLERY_CATEGORY_FIELDS` + forbidden-field frozenset.  
2. Admin `publish_selected` that cannot force-publish without consent rules.  
3. `apps/content/test_public_api_verification.py` — leak dump, bypass matrix, EXIF parametrize.  
4. Scratch migration run → `docs/CONSENT_RECONFIRM_LIST.csv`.  
5. Helper script `scripts/stage1_migration_safety.sh`.

---

## Known gaps (not STAGE 1 FAILs — FE / later stages)

1. **Faculty full `bio`:** public serializer exposes only `bio_short`. Demo STAGE 3 wants full `bio` on faculty **detail** pages. Backend does not yet provide a retrieve-only `bio` field — **do not fake on FE**; extend API in STAGE 2/3 (or a tiny STAGE 1 follow-up if you prefer).  
2. Frontend `tsc` / `next build` fail on `student_name` (testimonials) and `bio` (faculty detail) — expected until STAGE 3 sync.  
3. Playwright blocked this run because production build failed (no `.next`).  

---

## Gate results (this stage)

| Gate | Result |
| --- | --- |
| Backend pytest (Docker/Postgres/Redis) | PASS 176 |
| ruff | PASS |
| makemigrations --check | PASS |
| spectacular validate | PASS (0 errors) |
| Frontend lint | PASS |
| Frontend type-check | FAIL (API drift: `bio`, `student_name`) |
| Frontend build | FAIL (same) |
| Playwright | FAIL (no production build) |
