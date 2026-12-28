class ServiceError(Exception):
    """Base class for domain errors raised by services; rendered by app.api.errors."""

    status_code = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class ForbiddenError(ServiceError):
    """The caller is a member, but their role doesn't allow the action. (Non-members get
    NotFoundError instead, so they can't learn that the organization exists.)"""

    status_code = 403


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409
