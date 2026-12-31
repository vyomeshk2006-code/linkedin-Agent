"""Expected service errors that the HTTP layer can report safely."""


class UpstreamError(Exception):
    def __init__(self, service, *, timeout=False):
        self.service = service
        self.status_code = 504 if timeout else 502
        super().__init__(f"{service} {'timed out' if timeout else 'request failed'}. Please try again.")


class ConfigurationError(Exception):
    pass


class ConflictError(Exception):
    pass


class InputRequiredError(ValueError):
    """The user must provide something first. The message and code are shown to them."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)
