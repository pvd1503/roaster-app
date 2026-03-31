from django.apps import AppConfig


class RoastingConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'roasting'

    def ready(self):
        # Register Google Sheets sync signals
        from roasting.signals.sync_signals import register_signals
        register_signals()
