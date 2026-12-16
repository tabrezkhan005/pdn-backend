"""Guards for staging-only demo management commands."""

from __future__ import annotations

import os

from django.conf import settings
from django.core.management.base import CommandError


def settings_module_name() -> str:
    return (
        getattr(settings, "SETTINGS_MODULE", None)
        or os.environ.get("DJANGO_SETTINGS_MODULE", "")
        or ""
    )


def is_production_settings() -> bool:
    return settings_module_name().endswith("production")


def demo_commands_allowed() -> bool:
    """
    Allow seed_demo / reset_demo on staging (DEMO_FEATURES_ENABLED) or local DEBUG.
    Never allow under production settings module.
    """
    if is_production_settings():
        return False
    if getattr(settings, "DEMO_FEATURES_ENABLED", False):
        return True
    return bool(settings.DEBUG)


def assert_demo_commands_allowed(command_name: str = "this command") -> None:
    if demo_commands_allowed():
        return
    raise CommandError(
        f"Refusing to run {command_name}: only staging "
        f"(DEMO_FEATURES_ENABLED) or local DEBUG may seed/reset demo data. "
        f"Current DJANGO_SETTINGS_MODULE={settings_module_name()!r}."
    )
