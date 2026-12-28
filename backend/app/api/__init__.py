from fastapi import APIRouter

from . import applications, health, incidents, organizations, projects, remediations

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(organizations.router)
api_router.include_router(projects.router)
api_router.include_router(applications.router)
api_router.include_router(incidents.router)
api_router.include_router(remediations.router)

__all__ = ["api_router", "health"]
