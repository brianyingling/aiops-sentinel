"""One JSON error shape for every failure:

    {"error": {"code": "not_found", "message": "Application not found"}}

`code` comes from ERROR_CODES (part of the API contract, so pinned rather than derived from
Python's status phrases, which change between versions). Validation errors (422) add `details`.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..services import ServiceError

logger = logging.getLogger(__name__)


ERROR_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
    429: "too_many_requests",
    500: "internal_server_error",
}


def error_code(status_code: int) -> str:
    if status_code in ERROR_CODES:
        return ERROR_CODES[status_code]
    try:
        return HTTPStatus(status_code).phrase.lower().replace(" ", "_").replace("-", "_")
    except ValueError:
        return "error"


def error_response(status_code: int, message: str, details: list[dict[str, Any]] | None = None, headers=None):
    error: dict[str, Any] = {"code": error_code(status_code), "message": message}
    if details is not None:
        error["details"] = details
    return JSONResponse(status_code=status_code, content={"error": error}, headers=headers)


def _service_error(request: Request, exc: ServiceError):
    return error_response(exc.status_code, exc.detail)


def _http_error(request: Request, exc: StarletteHTTPException):
    # Covers HTTPException raised by dependencies (e.g. missing tenant → 401) and routing 404/405.
    message = exc.detail if isinstance(exc.detail, str) else HTTPStatus(exc.status_code).phrase
    return error_response(exc.status_code, message, headers=getattr(exc, "headers", None))


def _validation_error(request: Request, exc: RequestValidationError):
    # Only stable, JSON-safe fields; the raw `input`/`ctx` can echo user data back.
    details = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
    return error_response(422, "Request validation failed", details)


def _unhandled_error(request: Request, exc: Exception):
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    return error_response(500, "Internal server error")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ServiceError, _service_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(Exception, _unhandled_error)
