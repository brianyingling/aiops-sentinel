from fastapi import FastAPI

from .api import api_router, health
from .api.errors import register_exception_handlers

app = FastAPI(title="AIOps Sentinel API", version="0.1.0")

register_exception_handlers(app)
app.include_router(health.router)
app.include_router(api_router)
