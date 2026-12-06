"""Typed domain errors rendered as a consistent JSON shape.

{"error": {"code": "...", "message": "...", "blocked_by": [{"code": "...", "message": "...", "overridable": false}]}}
"""
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


@dataclass
class Blocker:
    code: str
    message: str
    # True only for eligibility checks an authorised user may override with an audited reason.
    overridable: bool = False


@dataclass
class DomainError(Exception):
    code: str
    message: str
    status: int = 400
    blocked_by: list[Blocker] = field(default_factory=list)


def not_found(what: str) -> DomainError:
    return DomainError("not_found", f"{what} not found", 404)


def forbidden(message: str = "You do not have access to this resource") -> DomainError:
    return DomainError("forbidden", message, 403)


def conflict(code: str, message: str, blocked_by: list[Blocker] | None = None) -> DomainError:
    return DomainError(code, message, 409, blocked_by or [])


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "blocked_by": [b.__dict__ for b in exc.blocked_by],
                }
            },
        )
