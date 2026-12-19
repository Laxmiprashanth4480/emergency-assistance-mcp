"""Domain errors with stable, machine-readable codes (SPEC §5 "Errors")."""

from __future__ import annotations

from enum import StrEnum
from typing import Any


class ErrorCode(StrEnum):
    UNAUTHENTICATED = "UNAUTHENTICATED"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class DomainError(Exception):
    """A business-rule failure. Raising one inside a write transaction rolls it back."""

    def __init__(self, code: ErrorCode, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code.value, "message": self.message, "details": self.details}

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"DomainError({self.code.value}, {self.message!r}, {self.details!r})"


def validation(message: str, field: str) -> DomainError:
    return DomainError(ErrorCode.VALIDATION_ERROR, message, {"field": field})


def not_found(kind: str, ident: str) -> DomainError:
    # Same message whether the record is missing or owned by another nonprofit (FR-2).
    return DomainError(ErrorCode.NOT_FOUND, f"{kind} '{ident}' was not found.", {"kind": kind, "id": ident})
