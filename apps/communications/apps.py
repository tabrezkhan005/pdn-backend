from django.apps import AppConfig


class CommunicationsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.communications"
    verbose_name = "Communications"

    def ready(self):
        # Register anymail / tracking signal handlers
        from . import signals  # noqa: F401
