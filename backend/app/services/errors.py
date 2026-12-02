class ServiceError(Exception):
    """A failure the user should understand; carries the HTTP status to report (and, optionally, a machine-readable code)."""

    def __init__(self, message: str, status_code: int = 400, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
