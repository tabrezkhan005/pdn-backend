"""STAGE 5: seed_demo / reset_demo guards and idempotency."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.academics.models import Batch, Branch, Certificate, Course, Faculty
from apps.accounts.models import StudentProfile, User
from apps.content.models import GalleryItem
from apps.demo.constants import (
    DEMO_ADMIN_USERNAME,
    DEMO_BRANCH_SLUGS,
    DEMO_COURSE_SLUGS,
    DEMO_GUARDIAN_PHONE,
)
from apps.demo.guards import assert_demo_commands_allowed, demo_commands_allowed
from apps.demo.seed_data import seed_demo_data, wipe_demo_data
from apps.fees.models import Invoice, Payment, Receipt


@pytest.mark.django_db
def test_seed_refuses_production_settings(settings, monkeypatch):
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "config.settings.production")
    settings.DEMO_FEATURES_ENABLED = False
    settings.DEBUG = False
    assert demo_commands_allowed() is False
    with pytest.raises(CommandError, match="production|Refusing"):
        assert_demo_commands_allowed("seed_demo")
    with pytest.raises(CommandError, match="Refusing"):
        call_command("seed_demo")


@pytest.mark.django_db
def test_seed_allowed_when_demo_features_enabled(settings):
    settings.DEMO_FEATURES_ENABLED = True
    settings.DEBUG = False
    assert demo_commands_allowed() is True


@pytest.mark.django_db
def test_seed_demo_idempotent_and_counts(settings):
    settings.DEMO_FEATURES_ENABLED = True

    s1 = seed_demo_data()
    assert s1["branches"] == 2
    assert s1["courses"] == 3
    assert s1["batches"] == 6
    assert s1["staff"] == 8
    assert s1["students"] == 30
    assert s1["sessions"] > 0
    assert s1["invoices"] >= 4
    assert s1["certificates"] >= 3

    assert User.objects.filter(username=DEMO_ADMIN_USERNAME).exists()
    assert User.objects.filter(phone=DEMO_GUARDIAN_PHONE).exists()
    assert Branch.objects.filter(slug__in=DEMO_BRANCH_SLUGS).count() == 2
    assert Course.objects.filter(slug__in=DEMO_COURSE_SLUGS).count() == 3
    assert Faculty.objects.filter(bio__contains="[PDN_DEMO]").count() >= 2
    assert GalleryItem.objects.filter(
        consent_confirmed=True, is_published=True
    ).exists()
    assert GalleryItem.objects.filter(
        contains_minors=True, consent_confirmed=False, is_published=False
    ).exists()
    assert Invoice.objects.filter(status=Invoice.Status.PAID).exists()
    assert Invoice.objects.filter(status=Invoice.Status.PARTIALLY_PAID).exists()
    assert Invoice.objects.filter(status=Invoice.Status.ISSUED).exists()
    assert Invoice.objects.filter(status=Invoice.Status.OVERDUE).exists()
    assert Payment.objects.filter(status=Payment.Status.CAPTURED).exists()
    assert Receipt.objects.exists()
    assert Certificate.objects.filter(status=Certificate.Status.REVOKED).exists()
    assert Certificate.objects.filter(status=Certificate.Status.ISSUED).exists()

    # One guardian with two children
    guardian_user = User.objects.get(phone=DEMO_GUARDIAN_PHONE)
    kids = StudentProfile.objects.filter(guardian__user=guardian_user)
    assert kids.count() >= 2

    s2 = seed_demo_data()
    assert s2["branches"] == s1["branches"]
    assert s2["courses"] == s1["courses"]
    assert s2["batches"] == s1["batches"]
    assert s2["students"] == s1["students"]
    assert s2["staff"] == s1["staff"]
    assert Branch.objects.filter(slug__in=DEMO_BRANCH_SLUGS).count() == 2
    assert StudentProfile.objects.filter(student_id__contains="-D-").count() == 30
    assert Batch.objects.filter(name__startswith="Demo Batch").count() == 6


@pytest.mark.django_db
def test_reset_demo_wipes_and_reseeds(settings):
    settings.DEMO_FEATURES_ENABLED = True
    seed_demo_data()
    assert StudentProfile.objects.filter(student_id__contains="-D-").count() == 30

    wipe_demo_data()
    assert StudentProfile.objects.filter(student_id__contains="-D-").count() == 0
    assert Branch.objects.filter(slug__in=DEMO_BRANCH_SLUGS).count() == 0
    assert User.objects.filter(username=DEMO_ADMIN_USERNAME).count() == 0

    call_command("reset_demo")
    assert StudentProfile.objects.filter(student_id__contains="-D-").count() == 30
    assert User.objects.filter(username=DEMO_ADMIN_USERNAME).exists()


@pytest.mark.django_db
def test_reset_demo_refuses_production(settings, monkeypatch):
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", "config.settings.production")
    settings.DEMO_FEATURES_ENABLED = False
    settings.DEBUG = False
    with pytest.raises(CommandError, match="Refusing"):
        call_command("reset_demo")
