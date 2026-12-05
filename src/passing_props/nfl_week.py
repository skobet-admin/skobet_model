"""NFL week labels and kickoff windows.

`2026-W13` means regular-season Week 13 of the 2026 NFL season, not ISO week 49.
The window is Thursday 00:00 through Tuesday 00:00 in America/New_York
(Thursday through Monday, inclusive). Week 1's Thursday lives in
config/nfl_calendar.json. Later weeks are seven days apart, except W22
(Super Bowl), which starts 14 days after W21 because of the bye week.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from passing_props.errors import FailClosedError
from passing_props.files import read_json, repo_root
from passing_props.validate import nfl_week_number, parse_timestamp

POSTSEASON = {
    19: "wild card",
    20: "divisional",
    21: "conference championships",
    22: "Super Bowl",
}
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _day_label(day: date) -> str:
    return f"{_WEEKDAYS[day.weekday()]} {_MONTHS[day.month - 1]} {day.day}, {day.year}"


@dataclass(frozen=True)
class WeekWindow:
    week_id: str
    season: int
    week: int
    start: datetime
    end: datetime
    label: str

    def contains(self, moment: datetime) -> bool:
        if moment.tzinfo is None:
            raise FailClosedError("kickoff timestamp must include a timezone", stage="lines")
        instant = moment.astimezone(timezone.utc)
        return self.start <= instant < self.end


def calendar_path():
    return repo_root() / "config" / "nfl_calendar.json"


def load_calendar(calendar: dict | None = None) -> dict:
    if calendar is not None:
        if not isinstance(calendar, dict):
            raise FailClosedError("NFL calendar must be a JSON object", stage="lines")
        return calendar
    path = calendar_path()
    if not path.is_file():
        raise FailClosedError(
            f"NFL calendar is missing at {path}. Refusing to guess week dates.",
            stage="lines",
        )
    return read_json(path, stage="lines")


def resolve_week_window(
    week_id: str,
    season: int,
    *,
    calendar: dict | None = None,
    stage: str = "lines",
) -> WeekWindow:
    """Return the kickoff window for an NFL week, or fail closed."""
    year, week = nfl_week_number(week_id, stage=stage)
    if year != season:
        raise FailClosedError(
            f"season {season} does not match week_id {week_id}",
            stage=stage,
        )
    data = load_calendar(calendar)
    tz_name = data.get("timezone")
    if not isinstance(tz_name, str) or not tz_name.strip():
        raise FailClosedError(
            "NFL calendar is missing timezone. Refusing to guess the week window.",
            stage=stage,
        )
    try:
        zone = ZoneInfo(tz_name.strip())
    except ZoneInfoNotFoundError:
        raise FailClosedError(
            f"NFL calendar timezone {tz_name!r} is not a known zone.",
            stage=stage,
        ) from None
    seasons = data.get("seasons")
    if not isinstance(seasons, dict):
        raise FailClosedError("NFL calendar is missing seasons.", stage=stage)
    season_row = seasons.get(str(season))
    if not isinstance(season_row, dict):
        raise FailClosedError(
            f"No week-1 Thursday configured for NFL season {season}. "
            "Add it to config/nfl_calendar.json. Refusing to guess the week window.",
            stage=stage,
        )
    raw_thursday = season_row.get("week1_thursday")
    if not isinstance(raw_thursday, str):
        raise FailClosedError(
            f"Season {season} week1_thursday is missing. Refusing to guess the week window.",
            stage=stage,
        )
    try:
        week1 = date.fromisoformat(raw_thursday)
    except ValueError:
        raise FailClosedError(
            f"Season {season} week1_thursday {raw_thursday!r} is not a YYYY-MM-DD date.",
            stage=stage,
        ) from None
    if week1.weekday() != 3:
        raise FailClosedError(
            f"Season {season} week1_thursday {raw_thursday} is a {week1.strftime('%A')}, not a Thursday. "
            "Refusing to guess the week window.",
            stage=stage,
        )
    # W01-W21 are consecutive weeks. W22 skips the Super Bowl bye.
    offset_days = 7 * (week - 1)
    if week == 22:
        offset_days = 7 * 20 + 14
    start_date = week1 + timedelta(days=offset_days)
    start = datetime.combine(start_date, time.min, tzinfo=zone)
    end = start + timedelta(days=5)
    monday = start_date + timedelta(days=4)
    role = POSTSEASON.get(week, "regular season")
    label = (
        f"NFL {role} {week_id}, {_day_label(start_date)} "
        f"through {_day_label(monday)} ({tz_name.strip()})"
    )
    return WeekWindow(
        week_id=week_id,
        season=season,
        week=week,
        start=start.astimezone(timezone.utc),
        end=end.astimezone(timezone.utc),
        label=label,
    )


def events_in_window(events: list, window: WeekWindow, *, stage: str = "lines") -> list[dict]:
    """Keep events whose commence_time is inside the window. Do not guess."""
    selected: list[dict] = []
    if not isinstance(events, list):
        raise FailClosedError("Odds API events response was not a list", stage=stage)
    for event in events:
        if not isinstance(event, dict):
            raise FailClosedError("Odds API event is not an object", stage=stage)
        event_id = event.get("id")
        if not isinstance(event_id, str) or not event_id:
            raise FailClosedError("Odds API event is missing an id", stage=stage)
        commence = event.get("commence_time")
        if not isinstance(commence, str) or not commence.strip():
            raise FailClosedError(
                f"Event {event_id} has no commence_time. "
                "Refusing to guess which NFL week it belongs to.",
                stage=stage,
            )
        kickoff = parse_timestamp(commence, where=f"event {event_id} commence_time", stage=stage)
        if window.contains(kickoff):
            selected.append(event)
    return selected
