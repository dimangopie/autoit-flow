"""Structured errors raised by the AutoIt Flow API."""

from __future__ import annotations


class AfError(Exception):
    """An expected AutoIt Flow failure with a stable machine-readable code."""

    def __init__(self, code: str, message: str, *, hint: str | None = None, details: object | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.hint = hint
        self.details = details

    def to_payload(self) -> dict:
        payload: dict = {"code": self.code, "message": self.message}
        if self.hint is not None:
            payload["hint"] = self.hint
        if self.details is not None:
            payload["details"] = self.details
        return payload

    def __str__(self) -> str:
        return self.message

