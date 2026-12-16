"""Redis distributed locks for periodic money / ops tasks."""

from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager

from django.conf import settings

logger = logging.getLogger(__name__)

# Lua: delete key only if value matches (safe release).
_RELEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
  return redis.call("del", KEYS[1])
end
return 0
"""


def _redis_client():
    from redis import Redis

    url = getattr(settings, "REDIS_URL", None) or settings.CELERY_BROKER_URL
    return Redis.from_url(url, decode_responses=True)


@contextmanager
def redis_lock(name: str, ttl_seconds: int = 3600):
    """
    Non-blocking Redis lock. Yields True if acquired, False if held elsewhere.

    Usage:
        with redis_lock("fees:reconcile") as acquired:
            if not acquired:
                return
            ...
    """
    key = f"pdn:lock:{name}"
    token = uuid.uuid4().hex
    client = _redis_client()
    acquired = bool(client.set(key, token, nx=True, ex=ttl_seconds))
    if not acquired:
        logger.warning("Lock busy; skipping work name=%s", name)
        yield False
        return
    try:
        yield True
    finally:
        try:
            client.eval(_RELEASE_LUA, 1, key, token)
        except Exception:
            logger.exception("Failed to release lock name=%s", name)
