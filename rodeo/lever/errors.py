"""Lever error types with stable classes for agents and CLI."""
from __future__ import annotations


class LeverError(Exception):
    """Base lever failure."""

    error_class = "lever_error"

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.retryable = retryable

    def as_dict(self) -> dict:
        return {
            "class": self.error_class,
            "message": str(self),
            "retryable": self.retryable,
        }


class LeverSchemaError(LeverError):
    error_class = "schema"


class LeverNetworkError(LeverError):
    """Stack asked for shared NAT / default network rewrite (Q7)."""

    error_class = "network_refused"


class LeverOwnershipError(LeverError):
    """Destroy refused for unmarked or foreign domain (Q4)."""

    error_class = "ownership"
