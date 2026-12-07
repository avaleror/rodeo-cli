"""Lever error types."""
from __future__ import annotations


class LeverError(Exception):
    """Base lever failure."""


class LeverSchemaError(LeverError):
    """A stack, inventory or plan document is invalid."""
