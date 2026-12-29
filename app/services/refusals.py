"""What a service raises when it won't do what was asked."""


class Refused(Exception):
    """``message`` is ready to show. The API answers with it and ``status_code`` (app/api/errors.py), so an
    endpoint doesn't have to catch it."""

    status_code = 400

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
