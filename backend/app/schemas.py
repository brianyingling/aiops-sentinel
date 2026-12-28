from typing import Any

from pydantic import BaseModel, Field


class ApplicationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    environment: str = Field(default="production", max_length=40)


class ApplicationOut(BaseModel):
    id: str
    name: str
    environment: str

    class Config:
        from_attributes = True


class IncidentCreate(BaseModel):
    application_id: str
    title: str = Field(min_length=1, max_length=300)
    severity: str = "warning"


class EvidenceCreate(BaseModel):
    evidence_type: str
    summary: str
    source_ref: dict[str, Any] = {}


class ApprovalDecision(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    approval_version: str
