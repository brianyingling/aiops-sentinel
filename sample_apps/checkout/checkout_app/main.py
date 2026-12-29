"""Entry point: ``uvicorn checkout_app.main:app``. ROLE decides which service runs."""

from checkout_app.app import create_app
from checkout_app.config import Settings
from checkout_app.telemetry import otlp_telemetry

# The SDK providers flush and shut down at interpreter exit (shutdown_on_exit defaults to True).
settings = Settings.from_env()
app = create_app(settings, otlp_telemetry(settings))
