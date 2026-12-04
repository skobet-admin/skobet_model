"""Fail-closed errors. Stages write these; they do not invent artifacts."""

from __future__ import annotations

from typing import Any


class FailClosedError(Exception):
    """A stage stopped because an input was missing, invalid, or incomplete."""

    def __init__(self, message: str, *, stage: str, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.stage = stage
        self.details = details or []

    def to_dict(self, *, week_id: str | None, season: int | None, generated_at: str) -> dict[str, Any]:
        return {
            "schema_version": "1.0",
            "stage": self.stage,
            "week_id": week_id,
            "season": season,
            "generated_at": generated_at,
            "error": str(self),
            "details": list(self.details),
        }


class StageFailure(Exception):
    """Research or lines failed. The arbiter was not started."""

    def __init__(self, failures: list[tuple[str, BaseException]]) -> None:
        self.failures = failures
        parts = [f"{name}: {exc}" for name, exc in failures]
        super().__init__("Pipeline halted; arbiter did not run. " + "; ".join(parts))
