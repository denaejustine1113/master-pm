"""Domain errors mapped to HTTP status codes by the API layer."""


class DomainError(Exception):
    status_code = 400

    def __init__(self, message: str, **detail):
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotFound(DomainError):
    status_code = 404


class Conflict(DomainError):
    """State does not allow this (gate not ready, plan locked, approval expired...)."""
    status_code = 409


class Invalid(DomainError):
    status_code = 422


class ConfirmationRequired(DomainError):
    """A typed YES is required and was missing or wrong."""
    status_code = 428
