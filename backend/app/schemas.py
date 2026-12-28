from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .database.models import Environment, Role

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class OrganizationOut(BaseModel):
    id: str
    name: str
    role: str  # the caller's role in this organization


class MemberCreate(BaseModel):
    user: str = Field(min_length=1, max_length=255, description="The member's X-User-ID (identity-provider subject)")
    role: Role


class MemberUpdate(BaseModel):
    role: Role


class MemberOut(BaseModel):
    user_id: str
    user: str
    role: Role


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str


class ApplicationCreate(BaseModel):
    project_id: str = Field(min_length=1, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    environment: Environment = Environment.PRODUCTION


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    name: str
    environment: Environment


class ServiceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class ServiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application_id: str
    name: str


class IncidentCreate(BaseModel):
    application_id: str
    title: str = Field(min_length=1, max_length=300)
    severity: str = "warning"


class IncidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    application_id: str
    title: str
    severity: str
    status: str


class EvidenceCreate(BaseModel):
    evidence_type: str
    summary: str
    source_ref: dict[str, Any] = {}


class ApprovalDecision(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    approval_version: str
