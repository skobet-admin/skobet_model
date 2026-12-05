"""Schema checks the Arbiter runs before it does anything else.

Invalid or missing artifacts raise FailClosedError. This module does not
fetch odds, call a model, or fill in missing fields.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema.exceptions import SchemaError

from passing_props.errors import FailClosedError
from passing_props.files import isoformat_z, read_json, repo_root, write_json

SCHEMA_VERSION = "1.0"
# NFL week numbers only: regular season W01-W18, postseason W19-W22.
# This is not an ISO calendar week (2026-W49 is rejected).
NFL_WEEK_PATTERN = r"^[0-9]{4}-W(0[1-9]|1[0-9]|2[0-2])$"
_NFL_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")
KINDS = ("research", "lines", "slate", "error")
TIMESTAMP_KEYS = {"generated_at", "pulled_at", "retrieved_at"}
# Clock skew allowed when rejecting timestamps from the future.
FUTURE_SKEW = timedelta(seconds=120)

_FORMAT_CHECKER = FormatChecker()


def schema_path(kind: str) -> Path:
    if kind not in KINDS:
        raise FailClosedError(
            f"Unknown artifact kind {kind!r}. Expected one of {', '.join(KINDS)}.",
            stage="validate",
        )
    return repo_root() / "schemas" / "v1" / f"{kind}.schema.json"


@lru_cache(maxsize=8)
def load_schema(kind: str) -> dict[str, Any]:
    path = schema_path(kind)
    schema = read_json(path, stage="validate")
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise FailClosedError(f"Schema {path} is invalid: {exc}", stage="validate") from None
    return schema


def nfl_week_number(week_id: str, *, stage: str = "validate") -> tuple[int, int]:
    """Return (season year, week number) for an NFL label such as 2026-W13."""
    match = _NFL_WEEK_RE.fullmatch(week_id) if isinstance(week_id, str) else None
    if match is None:
        raise FailClosedError(
            f"week_id must be an NFL week like 2026-W13, got {week_id!r}.",
            stage=stage,
        )
    year = int(match.group(1))
    week = int(match.group(2))
    if not 1 <= week <= 22:
        raise FailClosedError(
            f"{week_id} is not an NFL week. Regular season is W01-W18; "
            "postseason is W19 wild card, W20 divisional, W21 conference championships, "
            "W22 Super Bowl. ISO calendar weeks such as W49 are rejected.",
            stage=stage,
        )
    return year, week


def require_identity(week_id: str, season: int, *, stage: str = "validate") -> None:
    year, _week = nfl_week_number(week_id, stage=stage)
    if isinstance(season, bool) or not isinstance(season, int):
        raise FailClosedError(f"season must be an integer, got {season!r}", stage=stage)
    if year != season:
        raise FailClosedError(
            f"season {season} does not match week_id {week_id}",
            stage=stage,
        )


def parse_timestamp(value: str, *, where: str, stage: str = "validate") -> datetime:
    if not isinstance(value, str) or not value:
        raise FailClosedError(f"{where} is missing a timestamp", stage=stage)
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise FailClosedError(f"{where} is not ISO-8601: {exc}", stage=stage) from None
    if parsed.tzinfo is None:
        raise FailClosedError(f"{where} must include a timezone", stage=stage)
    return parsed.astimezone(timezone.utc)


def _format_error(error: Any) -> str:
    location = "/".join(str(part) for part in error.absolute_path) or "(root)"
    return f"{location}: {error.message}"


def _walk_timestamps(value: Any, visitor: Any, path: str = "") -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            child = f"{path}.{key}" if path else str(key)
            if key in TIMESTAMP_KEYS and isinstance(item, str):
                visitor(child, item)
            else:
                _walk_timestamps(item, visitor, child)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _walk_timestamps(item, visitor, f"{path}[{index}]")


def _quote_has_price(quote: dict[str, Any], index: int) -> None:
    american = [quote.get("over_odds_american"), quote.get("under_odds_american")]
    decimal = [quote.get("over_odds_decimal"), quote.get("under_odds_decimal")]
    if any(price is not None for price in american + decimal):
        return
    player = quote.get("player_name", "?")
    book = quote.get("book", "?")
    raise FailClosedError(
        f"quotes[{index}] ({player} @ {book}) has no American or decimal price",
        stage="validate",
    )


def _unique_ranks(slate: dict[str, Any]) -> None:
    ranks = [row.get("rank") for row in slate.get("candidates", [])]
    if len(ranks) != len(set(ranks)):
        raise FailClosedError("slate candidates have duplicate rank values", stage="validate")


def validate_artifact(
    data: dict[str, Any],
    kind: str,
    *,
    max_age_hours: float | None = None,
    now: datetime | None = None,
) -> None:
    """Validate one artifact. Raises FailClosedError and does not repair it."""
    week_id = data.get("week_id")
    if isinstance(week_id, str):
        nfl_week_number(week_id, stage="validate")
    schema = load_schema(kind)
    validator = Draft202012Validator(schema, format_checker=_FORMAT_CHECKER)
    errors = sorted(validator.iter_errors(data), key=lambda err: list(err.absolute_path))
    if errors:
        raise FailClosedError(
            f"{kind} artifact failed schema validation",
            stage="validate",
            details=[_format_error(err) for err in errors],
        )

    if kind == "error":
        week_id = data.get("week_id")
        season = data.get("season")
        if week_id is not None and season is not None:
            require_identity(week_id, season)
    else:
        require_identity(data["week_id"], data["season"])

    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        raise FailClosedError("now must be timezone-aware", stage="validate")
    moment = moment.astimezone(timezone.utc)

    def check_time(path: str, raw: str) -> None:
        parsed = parse_timestamp(raw, where=path)
        if parsed - moment > FUTURE_SKEW:
            raise FailClosedError(
                f"{path} is in the future ({raw})",
                stage="validate",
            )
        # The spec mentions staleness and does not define a window.
        # Only the top-level generated_at / pulled_at are aged, and only when asked.
        if max_age_hours is None or path not in {"generated_at", "pulled_at"}:
            return
        age = moment - parsed
        limit = timedelta(hours=max_age_hours)
        if age > limit:
            raise FailClosedError(
                f"{path} is stale ({raw} is older than {max_age_hours} hours). Re-run that stage.",
                stage="validate",
            )

    _walk_timestamps(data, check_time)

    if kind == "lines":
        for index, quote in enumerate(data["quotes"]):
            _quote_has_price(quote, index)
    if kind == "slate":
        _unique_ranks(data)


def max_age_from_env(explicit: float | None = None) -> float | None:
    if explicit is not None:
        if explicit < 0:
            raise FailClosedError("max age hours cannot be negative", stage="validate")
        return explicit
    import os

    raw = os.environ.get("PASSING_PROPS_MAX_AGE_HOURS", "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError:
        raise FailClosedError(
            "PASSING_PROPS_MAX_AGE_HOURS must be a number of hours.",
            stage="validate",
        ) from None
    if value < 0:
        raise FailClosedError("PASSING_PROPS_MAX_AGE_HOURS cannot be negative.", stage="validate")
    return value


def write_stage_error(
    path: Path,
    error: FailClosedError,
    *,
    week_id: str | None,
    season: int | None,
    now: datetime | None = None,
) -> None:
    payload = error.to_dict(
        week_id=week_id,
        season=season,
        generated_at=isoformat_z(now or datetime.now(timezone.utc)),
    )
    validate_artifact(payload, "error")
    write_json(path, payload)
