from typing import Annotated

from fastapi import APIRouter, Query

from ..database.models import AlertRule, AlertState
from ..schemas import AlertDetailOut, AlertOut, Page
from ..services import AlertView
from .deps import AlertServiceDep
from .pagination import Pagination

router = APIRouter(prefix="/alerts", tags=["alerts"])


def _fields(view: AlertView) -> dict:
    a = view.alert
    return dict(
        id=a.id,
        application_id=a.application_id,
        service_id=a.service_id,
        service_name=view.service_name,
        environment=view.environment,
        rule=a.rule,
        dependency=a.dependency,
        severity=a.severity,
        state=a.state,
        summary=a.summary,
        observed_value=a.observed_value,
        threshold=a.threshold,
        window_seconds=a.window_seconds,
        query=a.query,
        started_at=a.started_at,
        last_evaluated_at=a.last_evaluated_at,
        resolved_at=a.resolved_at,
        data_missing_since=a.data_missing_since,
        links=view.links,
    )


@router.get("", response_model=Page[AlertOut])
def list_alerts(
    page: Pagination,
    service: AlertServiceDep,
    state: Annotated[AlertState | None, Query()] = None,
    application_id: Annotated[str | None, Query(max_length=36)] = None,
    service_id: Annotated[str | None, Query(max_length=36)] = None,
    rule: Annotated[AlertRule | None, Query()] = None,
):
    views, total = service.list(
        page.limit, page.offset, state=state, application_id=application_id, service_id=service_id, rule=rule
    )
    return Page(items=[AlertOut(**_fields(v)) for v in views], total=total, limit=page.limit, offset=page.offset)


@router.get("/{alert_id}", response_model=AlertDetailOut)
def get_alert(alert_id: str, service: AlertServiceDep):
    view = service.get(alert_id)
    return AlertDetailOut(**_fields(view), evidence=view.alert.evidence)
