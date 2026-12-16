#!/usr/bin/env python3
"""
Verify login → CSRF-protected POST → logout through the Next.js same-origin
proxy (FRONTEND_BASE/api → Railway).

Usage:
  python scripts/verify_demo_auth_proxy.py --frontend-url https://app.vercel.app

Env defaults:
  DEMO_ADMIN_USERNAME / DEMO_ADMIN_PASSWORD (default demo_admin / demo-admin)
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


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--frontend-url",
        default=os.environ.get("FRONTEND_URL", "http://127.0.0.1:3000"),
        help="Vercel / Next origin (proxy host)",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("DEMO_ADMIN_USERNAME", "demo_admin"),
    )
    parser.add_argument(
        "--password",
        default=os.environ.get("DEMO_ADMIN_PASSWORD", "demo-admin"),
    )
    args = parser.parse_args()
    base = args.frontend_url.rstrip("/")
    api = f"{base}/api"

    session = requests.Session()
    session.headers.update({"Referer": base + "/"})

    # 1) CSRF cookie via proxy
    r = session.get(f"{api}/v1/auth/csrf/", timeout=30)
    if r.status_code != 200:
        fail(f"GET /api/v1/auth/csrf/ → {r.status_code}")
    if "csrftoken" not in session.cookies:
        fail("csrftoken cookie missing after CSRF handshake")
    ok("CSRF cookie set via proxy")

    csrf = session.cookies.get("csrftoken")
    # 2) Password login (username + password)
    r = session.post(
        f"{api}/v1/auth/login/",
        json={"username": args.username, "password": args.password},
        headers={"X-CSRFToken": csrf},
        timeout=30,
    )
    if r.status_code != 200:
        fail(f"POST login → {r.status_code}: {r.text[:300]}")
    ok(f"Logged in as {args.username}")

    # 3) Authenticated GET
    r = session.get(f"{api}/v1/auth/me/", timeout=30)
    if r.status_code != 200:
        fail(f"GET /me/ → {r.status_code}")
    ok(f"Session works (role={r.json().get('role')})")

    # 4) CSRF-protected POST (logout)
    csrf = session.cookies.get("csrftoken") or csrf
    r = session.post(
        f"{api}/v1/auth/logout/",
        headers={"X-CSRFToken": csrf},
        timeout=30,
    )
    if r.status_code not in (200, 204):
        fail(f"POST logout → {r.status_code}")
    ok("Logout via proxy")

    r = session.get(f"{api}/v1/auth/me/", timeout=30)
    if r.status_code not in (401, 403):
        fail(f"Expected unauthenticated /me/ after logout, got {r.status_code}")
    ok("Session cleared")
    print("verify_demo_auth_proxy: PASS")


if __name__ == "__main__":
    main()
