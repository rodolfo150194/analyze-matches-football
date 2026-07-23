from django.apps import AppConfig


class PredictionsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'predictions'

    def ready(self):
        """Import signals when app is ready"""
        # Parked: depends on the Bet model, which is decoupled from the
        # active process for now (see predictions/migrations/_parked/).
        # import predictions.signals  # noqa
