"""Redis lock prevents overlapping periodic money tasks."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from apps.fees.tasks import (
    apply_late_fees_task,
    generate_recurring_invoices,
    run_daily_reconciliation_task,
)


@contextmanager
def _lock_busy(*_args, **_kwargs):
    yield False


@contextmanager
def _lock_free(*_args, **_kwargs):
    yield True


@pytest.mark.django_db
def test_reconciliation_skips_when_lock_held():
    with patch("apps.fees.tasks.redis_lock", _lock_busy):
        with patch(
            "apps.fees.services_reconciliation.run_daily_reconciliation"
        ) as mock_run:
            result = run_daily_reconciliation_task()
        assert result == "skipped-lock"
        mock_run.assert_not_called()


@pytest.mark.django_db
def test_reconciliation_runs_when_lock_acquired():
    report = MagicMock()
    report.report_date = "2026-01-01"
    report.matched_count = 0
    report.missing_here = []
    report.recorded_missed_count = 0
    report.id = "rep-1"

    with patch("apps.fees.tasks.redis_lock", _lock_free):
        with patch(
            "apps.fees.services_reconciliation.run_daily_reconciliation",
            return_value=report,
        ):
            result = run_daily_reconciliation_task()
    assert result == "rep-1"


@pytest.mark.django_db
def test_invoice_and_late_fee_tasks_respect_lock():
    with patch("apps.fees.tasks.redis_lock", _lock_busy):
        assert generate_recurring_invoices() == "skipped-lock"
        assert apply_late_fees_task() == "skipped-lock"


@pytest.mark.django_db
def test_redis_lock_exclusive():
    from common.locks import redis_lock

    with redis_lock("fees:test_exclusive", ttl_seconds=30) as first:
        assert first is True
        with redis_lock("fees:test_exclusive", ttl_seconds=30) as second:
            assert second is False
