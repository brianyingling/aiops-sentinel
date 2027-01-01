from fastapi import APIRouter

from . import alerts, applications, health, incidents, members, organizations, projects, remediations

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(organizations.router)
api_router.include_router(members.router)
api_router.include_router(projects.router)
api_router.include_router(applications.router)
api_router.include_router(incidents.router)
api_router.include_router(remediations.router)
api_router.include_router(alerts.router)

__all__ = ["api_router", "health"]
