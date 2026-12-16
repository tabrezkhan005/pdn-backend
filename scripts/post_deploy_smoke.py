#!/usr/bin/env python3
"""
Post-deploy smoke against frontend + backend base URLs.

Checks: health, public page, enquiry+consent, login per demo role,
protected endpoint with/without session, demo outbox (admin),
simulate payment producing a CAPTURED payment (receipt generated async).

Usage:
  python scripts/post_deploy_smoke.py \\
    --frontend-url https://….vercel.app \\
    --backend-url https://….up.railway.app \\
    --via-proxy

Non-zero exit on any failure.
"""

from __future__ import annotations

import argparse
import os
import sys

import requests


def fail(msg: str) -> None:
    print(f"FAIL: {msg}", file=sys.stderr)
    sys.exit(1)


def ok(msg: str) -> None:
    print(f"OK: {msg}")


def api_root(backend: str) -> str:
    b = backend.rstrip("/")
    return b if b.endswith("/api") else f"{b}/api"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--frontend-url", required=True)
    parser.add_argument("--backend-url", required=True)
    parser.add_argument(
        "--via-proxy",
        action="store_true",
        help="Hit APIs via frontend /api rewrite instead of backend origin",
    )
    parser.add_argument(
        "--api-only",
        action="store_true",
        help="Skip frontend HTML home check (API/smoke only; for local staging API)",
    )
    args = parser.parse_args()

    fe = args.frontend_url.rstrip("/")
    be = args.backend_url.rstrip("/")
    api = f"{fe}/api" if args.via_proxy else api_root(be)

    r = requests.get(f"{be}/health/", timeout=30)
    if r.status_code != 200 or r.json().get("status") != "ok":
        fail(f"health → {r.status_code} {r.text[:200]}")
    ok("Backend /health/")

    if not args.api_only:
        r = requests.get(fe + "/", timeout=30)
        if r.status_code != 200:
            fail(f"frontend / → {r.status_code}")
        ok("Frontend home")
    else:
        ok("Frontend home skipped (--api-only)")

    session = requests.Session()
    session.headers.update({"Referer": fe + "/"})

    r = session.get(f"{api}/v1/auth/csrf/", timeout=30)
    csrf = session.cookies.get("csrftoken")
    if r.status_code != 200 or not csrf:
        fail("CSRF bootstrap failed")

    consent_version = os.environ.get("PUBLIC_CONSENT_TEXT_VERSION", "consent-2026-11-30")
    privacy_version = os.environ.get(
        "PUBLIC_PRIVACY_POLICY_VERSION", "privacy-2026-11-30"
    )
    payload = {
        "student_name": "Smoke Child",
        "parent_name": "Smoke Parent",
        "email": "smoke.parent@demo.pdn.test",
        "phone": "+919900009999",
        "course_interest": "Demo Kuchipudi Core",
        "consent_given": True,
        "consent_text_version": consent_version,
        "privacy_policy_version": privacy_version,
    }
    r = session.post(
        f"{api}/v1/communications/enquiries/",
        json=payload,
        headers={"X-CSRFToken": csrf},
        timeout=30,
    )
    if r.status_code not in (200, 201):
        fail(f"enquiry → {r.status_code}: {r.text[:400]}")
    ok("Enquiry with consent")

    bare = requests.Session()
    r = bare.get(f"{api}/v1/auth/me/", timeout=30)
    if r.status_code not in (401, 403):
        fail(f"expected 401/403 for anonymous /me/, got {r.status_code}")
    ok("Protected endpoint rejects anonymous")

    def password_login(username: str, password: str) -> requests.Session:
        s = requests.Session()
        s.headers.update({"Referer": fe + "/"})
        s.get(f"{api}/v1/auth/csrf/", timeout=30)
        token = s.cookies.get("csrftoken")
        resp = s.post(
            f"{api}/v1/auth/login/",
            json={"username": username, "password": password},
            headers={"X-CSRFToken": token},
            timeout=30,
        )
        if resp.status_code != 200:
            fail(f"login {username} → {resp.status_code}: {resp.text[:200]}")
        return s

    admin_user = os.environ.get("DEMO_ADMIN_USERNAME", "demo_admin")
    admin_pass = os.environ.get("DEMO_ADMIN_PASSWORD", "demo-admin")
    teacher_user = os.environ.get("DEMO_TEACHER_USERNAME", "demo_teacher")
    teacher_pass = os.environ.get("DEMO_TEACHER_PASSWORD", "demo-teacher")
    student_user = os.environ.get("DEMO_STUDENT_USERNAME", "demo_student")
    student_pass = os.environ.get("DEMO_STUDENT_PASSWORD", "demo-student")
    guardian_user = os.environ.get("DEMO_GUARDIAN_USERNAME", "demo_guard0")
    guardian_pass = os.environ.get("DEMO_GUARDIAN_PASSWORD", "demo-guardian")

    admin = password_login(admin_user, admin_pass)
    if admin.get(f"{api}/v1/auth/me/", timeout=30).json().get("role") != "ADMIN":
        fail("Admin login did not return ADMIN role")
    ok("Admin login")
    password_login(teacher_user, teacher_pass)
    ok("Teacher login")
    password_login(student_user, student_pass)
    ok("Student login")

    r = admin.get(f"{api}/v1/demo/outbox/", timeout=30)
    if r.status_code != 200:
        fail(
            f"demo outbox → {r.status_code} "
            "(requires staging DEMO_FEATURES_ENABLED + admin session)"
        )
    ok("Demo outbox (admin)")

    g = password_login(guardian_user, guardian_pass)
    ok("Guardian login")

    r = g.get(f"{api}/v1/auth/me/", timeout=30)
    if r.status_code != 200:
        fail(f"guardian /me/ → {r.status_code}")
    ok("Protected endpoint with session")

    r = g.get(f"{api}/v1/payments/invoices/", timeout=30)
    if r.status_code != 200:
        fail(f"invoices → {r.status_code}")
    invoices = r.json().get("results") or r.json()
    unpaid = [i for i in invoices if int(i.get("balance_paise") or 0) > 0]
    if not unpaid:
        fail("No unpaid invoices for guardian to simulate payment")
    inv = unpaid[0]
    token = g.cookies.get("csrftoken")
    r = g.post(
        f"{api}/v1/demo/simulate-payment/",
        json={
            "student_id": inv["student"],
            "invoice_ids": [inv["id"]],
            "amount_paise": inv["balance_paise"],
        },
        headers={"X-CSRFToken": token},
        timeout=60,
    )
    if r.status_code != 200:
        fail(f"simulate-payment → {r.status_code}: {r.text[:400]}")
    body = r.json()
    payment_id = str(body.get("id") or "")
    if not payment_id:
        fail("simulate-payment missing payment id")
    if body.get("status") != "CAPTURED":
        fail(f"expected CAPTURED payment, got {body.get('status')}")
    if not body.get("receipt_id") and not body.get("receipt_number"):
        fail("simulate-payment did not return a receipt (expected exactly one)")
    ok(
        f"Simulated payment CAPTURED ({payment_id}) with receipt "
        f"{body.get('receipt_number') or body.get('receipt_id')}"
    )

    print("post_deploy_smoke: PASS")


if __name__ == "__main__":
    main()
