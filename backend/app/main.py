from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import api_router, health
from .database import models  # noqa: F401  (registers tables on Base.metadata)
from .database.session import Base, engine
from .services import ServiceError

Base.metadata.create_all(bind=engine)  # Use Alembic migrations outside this starter.

app = FastAPI(title="AIOps Sentinel API", version="0.1.0")


@app.exception_handler(ServiceError)
def handle_service_error(request: Request, exc: ServiceError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


app.include_router(health.router)
app.include_router(api_router)
