"""Liveness and readiness helpers for /health/ endpoints."""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from django.conf import settings
from django.db import connection
from django.http import JsonResponse

logger = logging.getLogger(__name__)

CELERY_HEARTBEAT_KEY = "pdn:celery:worker_heartbeat"
CELERY_HEARTBEAT_MAX_AGE_SECONDS = 300


def _redis_client():
    from redis import Redis

    url = getattr(settings, "REDIS_URL", None) or settings.CELERY_BROKER_URL
    return Redis.from_url(url, decode_responses=True)


def check_database() -> tuple[bool, str]:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True, "connected"
    except Exception as exc:
        return False, str(exc)


def check_redis() -> tuple[bool, str]:
    try:
        client = _redis_client()
        if client.ping():
            return True, "connected"
        return False, "ping failed"
    except Exception as exc:
        return False, str(exc)


def record_celery_worker_heartbeat() -> str:
    """Workers call this so /health/celery/ can see recent activity."""
    client = _redis_client()
    stamp = datetime.now(UTC).isoformat()
    client.set(CELERY_HEARTBEAT_KEY, stamp, ex=CELERY_HEARTBEAT_MAX_AGE_SECONDS * 2)
    return stamp


def check_celery_heartbeat() -> tuple[bool, str]:
    try:
        client = _redis_client()
        stamp = client.get(CELERY_HEARTBEAT_KEY)
        if not stamp:
            return False, "no heartbeat"
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            return False, "invalid heartbeat"
        age = (datetime.now(UTC) - when).total_seconds()
        if age > CELERY_HEARTBEAT_MAX_AGE_SECONDS:
            return False, f"stale ({int(age)}s)"
        return True, f"ok ({int(age)}s ago)"
    except Exception as exc:
        return False, str(exc)


def health_liveness(request):
    """Liveness: database + Redis must be reachable."""
    db_ok, db_detail = check_database()
    redis_ok, redis_detail = check_redis()
    payload = {
        "status": "ok" if db_ok and redis_ok else "error",
        "database": db_detail if db_ok else f"error: {db_detail}",
        "redis": redis_detail if redis_ok else f"error: {redis_detail}",
    }
    if db_ok:
        payload["database"] = "connected"
    if redis_ok:
        payload["redis"] = "connected"
    return JsonResponse(payload, status=200 if (db_ok and redis_ok) else 503)


def celery_readiness(request):
    """Readiness: recent Celery worker heartbeat in Redis."""
    ok, detail = check_celery_heartbeat()
    return JsonResponse(
        {"status": "ok" if ok else "error", "celery": detail},
        status=200 if ok else 503,
    )
