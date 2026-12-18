"""One error format for every service."""

from collections.abc import Mapping
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from syncbridge_common.context import get_correlation_id

HTTP_ERROR_CODES = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}


class AppError(Exception):
    """An expected failure whose code, message and details are safe to return."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or []


def error_response(
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, Any]] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    error = {
        "code": code,
        "message": message,
        "details": details or [],
        "correlation_id": get_correlation_id(),
    }
    return JSONResponse({"error": error}, status_code=status_code, headers=headers)


async def handle_app_error(request: Request, error: AppError) -> JSONResponse:
    return error_response(error.status_code, error.code, error.message, error.details)


async def handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
    code = HTTP_ERROR_CODES.get(error.status_code, "HTTP_ERROR")
    message = HTTPStatus(error.status_code).phrase
    return error_response(error.status_code, code, message, headers=error.headers)


async def handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    problems = error.errors()
    # The rejected input is left out, since it can contain personal data.
    details = [
        {"field": ".".join(str(part) for part in problem["loc"]), "message": problem["msg"]}
        for problem in problems
    ]
    if any(problem["type"] == "json_invalid" for problem in problems):
        return error_response(400, "MALFORMED_REQUEST", "The request body is not valid JSON.")
    if any(problem["type"] == "missing" and problem["loc"][0] == "header" for problem in problems):
        return error_response(400, "MISSING_HEADER", "A required header is missing.", details)
    return error_response(422, "VALIDATION_FAILED", "The request is not valid.", details)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, handle_app_error)
    app.add_exception_handler(HTTPException, handle_http_error)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
