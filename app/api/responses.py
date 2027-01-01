"""The response envelope and the error type every route uses.

Every response from this service, success or failure, has the same shape:

    {"data": <payload or null>, "error": <null or {"code", "message", "fields"?}>}
"""

from typing import Any

from fastapi.responses import JSONResponse


def success(data: Any, status_code: int = 200) -> JSONResponse:
    return JSONResponse({"data": data, "error": None}, status_code=status_code)


def failure(
    status_code: int, code: str, message: str, fields: dict[str, str] | None = None
) -> JSONResponse:
    error: dict[str, Any] = {"code": code, "message": message}
    if fields:
        error["fields"] = fields
    return JSONResponse({"data": None, "error": error}, status_code=status_code)


class ApiError(Exception):
    """Raise from a route to return an enveloped error with a specific status."""

    def __init__(
        self, status_code: int, code: str, message: str, fields: dict[str, str] | None = None
    ):
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.fields = fields
