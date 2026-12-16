"""Tests for liveness and Celery readiness endpoints."""

from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from django.test import Client

from common.health import CELERY_HEARTBEAT_KEY, record_celery_worker_heartbeat


@pytest.mark.django_db
class TestHealthEndpoint:
    """Verify /health/ checks database + Redis."""

    def test_health_returns_ok(self, client: Client):
        response = client.get("/health/")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert data["database"] == "connected"
        assert data["redis"] == "connected"

    def test_health_content_type(self, client: Client):
        response = client.get("/health/")
        assert response["Content-Type"] == "application/json"

    def test_health_redis_down(self, client: Client):
        with patch("common.health.check_redis", return_value=(False, "connection refused")):
            response = client.get("/health/")
        assert response.status_code == 503
        assert response.json()["status"] == "error"


@pytest.mark.django_db
class TestCeleryReadiness:
    def test_celery_ready_without_heartbeat(self, client: Client):
        # Clear any prior key
        from common.health import _redis_client

        _redis_client().delete(CELERY_HEARTBEAT_KEY)
        response = client.get("/health/celery/")
        assert response.status_code == 503
        assert response.json()["status"] == "error"

    def test_celery_ready_with_fresh_heartbeat(self, client: Client):
        record_celery_worker_heartbeat()
        response = client.get("/health/celery/")
        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "ok"
        assert "ok" in data["celery"]

    def test_celery_ready_stale_heartbeat(self, client: Client):
        from common.health import _redis_client

        stale = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
        _redis_client().set(CELERY_HEARTBEAT_KEY, stale, ex=600)
        response = client.get("/health/celery/")
        assert response.status_code == 503
