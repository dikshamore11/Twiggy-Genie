"""Typed application errors and the JSON error envelope.

Every error response has the shape:
    {"error": {"code": "...", "message": "...", "details": ...}}
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class ErrorCode:
    VALIDATION_ERROR = "VALIDATION_ERROR"
    UNAUTHORIZED = "UNAUTHORIZED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    EMAIL_TAKEN = "EMAIL_TAKEN"
    RATE_LIMITED = "RATE_LIMITED"
    DISABLED = "DISABLED"
    INTERNAL = "INTERNAL_ERROR"
    # commerce
    DIET_VIOLATION = "DIET_VIOLATION"
    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    RESTAURANT_CLOSED = "RESTAURANT_CLOSED"
    CART_RESTAURANT_CONFLICT = "CART_RESTAURANT_CONFLICT"
    CART_EMPTY = "CART_EMPTY"
    QUANTITY_LIMIT = "QUANTITY_LIMIT"
    NO_ADDRESS = "NO_ADDRESS"
    UNSAFE_CART = "UNSAFE_CART"
    HIGH_VALUE_ACK_REQUIRED = "HIGH_VALUE_ACK_REQUIRED"
    SPENDING_CAP_EXCEEDED = "SPENDING_CAP_EXCEEDED"
    CONFIRMATION_INVALID = "CONFIRMATION_INVALID"
    CONFIRMATION_EXPIRED = "CONFIRMATION_EXPIRED"
    CONFIRMATION_USED = "CONFIRMATION_USED"
    CONFIRMATION_STALE = "CONFIRMATION_STALE"
    CANCEL_NOT_ALLOWED = "CANCEL_NOT_ALLOWED"


class AppError(Exception):
    def __init__(
        self, code: str, message: str, status_code: int = 400, details: Any = None,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details
        self.headers = headers


class NotFound(AppError):
    def __init__(self, what: str = "Resource"):
        super().__init__(ErrorCode.NOT_FOUND, f"{what} not found.", 404)


class Unauthorized(AppError):
    def __init__(self, message: str = "Missing or invalid bearer token."):
        super().__init__(
            ErrorCode.UNAUTHORIZED, message, 401, headers={"WWW-Authenticate": "Bearer"}
        )


def error_body(code: str, message: str, details: Any = None) -> dict:
    body: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        body["details"] = details
    return {"error": body}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            error_body(exc.code, exc.message, exc.details), exc.status_code, headers=exc.headers
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
            for e in exc.errors()
        ]
        return JSONResponse(
            error_body(ErrorCode.VALIDATION_ERROR, "Request validation failed.", jsonable_encoder(details)),
            422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {401: ErrorCode.UNAUTHORIZED, 403: ErrorCode.FORBIDDEN, 404: ErrorCode.NOT_FOUND}.get(
            exc.status_code, f"HTTP_{exc.status_code}"
        )
        return JSONResponse(
            error_body(code, str(exc.detail)), exc.status_code, headers=getattr(exc, "headers", None)
        )
