"""Parsing failures with stable reasons (ADR-006, ADR-009).

A parser never returns an empty extraction for a document it could not read:
it raises :class:`ParseError` with a reason that a caller (today a test or the
service, later a job row) can persist and display. The reason strings are stable
so the API and jobs can branch on them.
"""

from __future__ import annotations


class ParseError(ValueError):
    """A document could not be parsed. ``reason`` is the stable machine code."""

    def __init__(self, reason: str, detail: str) -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}")


class ParseTargetNotFound(LookupError):
    """No ContentVersion with that id exists in the scope's Knowledge Base."""
