from datetime import datetime, timedelta, timezone

import pytest

from passing_props.errors import FailClosedError
from passing_props.nfl_week import resolve_week_window
from passing_props.validate import NFL_WEEK_PATTERN, load_schema, validate_artifact
from passing_props.files import read_json

UTC = timezone.utc


def test_2026_week_13_is_thursday_through_monday_eastern():
    window = resolve_week_window("2026-W13", 2026)
    assert window.start == datetime(2026, 12, 3, 5, 0, tzinfo=UTC)
    assert window.end == datetime(2026, 12, 8, 5, 0, tzinfo=UTC)
    assert "Thu Dec 3, 2026 through Mon Dec 7, 2026" in window.label
    # Monday night, already Tuesday in UTC, still Week 13.
    assert window.contains(datetime(2026, 12, 8, 1, 15, tzinfo=UTC))
    # Thursday of Week 14.
    assert not window.contains(datetime(2026, 12, 10, 18, 0, tzinfo=UTC))


def test_super_bowl_week_skips_the_bye():
    conference = resolve_week_window("2026-W21", 2026)
    divisional = resolve_week_window("2026-W20", 2026)
    super_bowl = resolve_week_window("2026-W22", 2026)
    assert conference.start - divisional.start == timedelta(days=7)
    assert super_bowl.start - conference.start == timedelta(days=14)


def test_missing_season_and_non_thursday_fail_closed():
    with pytest.raises(FailClosedError, match="week-1 Thursday"):
        resolve_week_window("2031-W01", 2031)
    with pytest.raises(FailClosedError, match="not a Thursday"):
        resolve_week_window(
            "2026-W01",
            2026,
            calendar={
                "timezone": "America/New_York",
                "seasons": {"2026": {"week1_thursday": "2026-09-09"}},
            },
        )


def test_schema_week_pattern_rejects_iso_weeks(fixtures):
    for kind in ("research", "lines", "slate"):
        assert load_schema(kind)["properties"]["week_id"]["pattern"] == NFL_WEEK_PATTERN
    data = read_json(fixtures / "research.valid.json", stage="validate")
    data["week_id"] = "2026-W49"
    with pytest.raises(FailClosedError, match="not an NFL week"):
        validate_artifact(data, "research", now=datetime(2026, 12, 4, 19, 0, tzinfo=UTC))
