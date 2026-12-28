class ServiceError(Exception):
    """Base class for domain errors raised by services; mapped to HTTP responses in main.py."""

    status_code = 400

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    status_code = 409
