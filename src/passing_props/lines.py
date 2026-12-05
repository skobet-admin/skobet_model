"""Deterministic NFL QB passing-prop lines.

This module calls The Odds API (or replays a saved response). It does not
import a model client and it does not invent prices. HTTP errors, invalid
prices, and an empty passing board fail closed.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from passing_props.errors import FailClosedError
from passing_props.files import clear_file, isoformat_z, read_json, redact, write_json
from passing_props.nfl_week import events_in_window, resolve_week_window
from passing_props.validate import parse_timestamp, require_identity, validate_artifact, write_stage_error

SPORT_KEY = "americanfootball_nfl"
MARKET_MAP = {
    "player_pass_yds": "pass_yards",
    "player_pass_tds": "pass_tds",
    "player_pass_completions": "completions",
}
DEFAULT_MARKET_KEYS = tuple(MARKET_MAP)
PROVIDER = "the-odds-api"


class OddsTransport(Protocol):
    def list_events(self) -> list[dict[str, Any]]:
        """Return the events array from the odds provider."""

    def event_odds(self, event_id: str, markets: list[str]) -> dict[str, Any]:
        """Return one event odds payload."""


class UrllibOddsTransport:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        regions: str,
        bookmakers: str | None = None,
        timeout: float = 30.0,
        opener: Any = None,
    ) -> None:
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.regions = regions
        self.bookmakers = bookmakers
        self.timeout = timeout
        self._opener = opener or urllib.request.urlopen

    def list_events(self) -> list[dict[str, Any]]:
        payload = self._get(f"/sports/{SPORT_KEY}/events", {})
        if not isinstance(payload, list) or any(not isinstance(row, dict) for row in payload):
            raise FailClosedError(
                "Odds API events response was not a list of objects",
                stage="lines",
            )
        return payload

    def event_odds(self, event_id: str, markets: list[str]) -> dict[str, Any]:
        params = {
            "regions": self.regions,
            "markets": ",".join(markets),
            "oddsFormat": "american",
        }
        if self.bookmakers:
            params["bookmakers"] = self.bookmakers
        safe_id = urllib.parse.quote(event_id, safe="")
        payload = self._get(f"/sports/{SPORT_KEY}/events/{safe_id}/odds", params)
        if not isinstance(payload, dict):
            raise FailClosedError(f"Odds API payload for {event_id} was not an object", stage="lines")
        return payload

    def _get(self, path: str, params: dict[str, str]) -> Any:
        query = {"apiKey": self.api_key, **params}
        url = f"{self.base_url}{path}?{urllib.parse.urlencode(query)}"
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "User-Agent": "skobet-passing-props/1.0",
            },
        )
        try:
            with self._opener(request, timeout=self.timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", errors="replace")[:300]
            except Exception:
                detail = ""
            raise FailClosedError(
                f"Odds API HTTP {exc.code}",
                stage="lines",
                details=[redact(detail, self.api_key), redact(url, self.api_key)],
            ) from None
        except urllib.error.URLError as exc:
            raise FailClosedError(
                f"Odds API request failed: {redact(str(exc.reason), self.api_key)}",
                stage="lines",
            ) from None
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise FailClosedError(f"Odds API returned invalid JSON: {exc}", stage="lines") from None


class ReplayTransport:
    """Replay a saved events/odds payload. This is not a sample book."""

    def __init__(self, payload: dict[str, Any]) -> None:
        events = payload.get("events")
        odds = payload.get("odds")
        if not isinstance(events, list) or not isinstance(odds, dict):
            raise FailClosedError(
                "Replay file must contain events (array) and odds (object keyed by event id).",
                stage="lines",
            )
        self._events = [row for row in events if isinstance(row, dict)]
        if len(self._events) != len(events):
            raise FailClosedError("Replay events must be JSON objects", stage="lines")
        self._odds = odds

    def list_events(self) -> list[dict[str, Any]]:
        return self._events

    def event_odds(self, event_id: str, markets: list[str]) -> dict[str, Any]:
        del markets
        if event_id not in self._odds:
            raise FailClosedError(f"Replay file has no odds for event {event_id}.", stage="lines")
        odds = self._odds[event_id]
        if not isinstance(odds, dict):
            raise FailClosedError(f"Replay odds for {event_id} are not an object.", stage="lines")
        return odds


def coerce_american(price: Any, *, where: str) -> int:
    if isinstance(price, bool) or not isinstance(price, (int, float)):
        raise FailClosedError(f"{where} price is not a number", stage="lines")
    if isinstance(price, float) and not price.is_integer():
        raise FailClosedError(
            f"{where} price {price} is not an American odds integer. Refusing to convert it.",
            stage="lines",
        )
    american = int(price)
    if -100 < american < 100:
        raise FailClosedError(
            f"{where} price {american} is not valid American odds. Refusing to convert it.",
            stage="lines",
        )
    return american


def parse_event_quotes(
    payload: dict[str, Any],
    *,
    event_id: str,
    generated_at: str,
) -> list[dict[str, Any]]:
    bookmakers = payload.get("bookmakers")
    if bookmakers is None:
        bookmakers = []
    if not isinstance(bookmakers, list):
        raise FailClosedError(f"Event {event_id} bookmakers was not a list", stage="lines")
    resolved_event = payload.get("id") or event_id
    if not isinstance(resolved_event, str) or not resolved_event:
        raise FailClosedError(f"Event {event_id} is missing an id", stage="lines")
    quotes: list[dict[str, Any]] = []
    for book in bookmakers:
        if not isinstance(book, dict):
            raise FailClosedError(f"Event {event_id} has a bookmaker that is not an object", stage="lines")
        title = book.get("title")
        if not isinstance(title, str) or not title.strip():
            raise FailClosedError(f"Event {event_id} has a bookmaker without a title", stage="lines")
        markets = book.get("markets")
        if not isinstance(markets, list):
            raise FailClosedError(f"Book {title} markets was not a list", stage="lines")
        pulled_at = generated_at
        if book.get("last_update"):
            parse_timestamp(str(book["last_update"]), where=f"{title} last_update", stage="lines")
            pulled_at = str(book["last_update"])
        for market in markets:
            if not isinstance(market, dict):
                raise FailClosedError(f"Book {title} has a market that is not an object", stage="lines")
            internal = MARKET_MAP.get(str(market.get("key")))
            if internal is None:
                continue
            outcomes = market.get("outcomes")
            if not isinstance(outcomes, list):
                raise FailClosedError(f"Book {title} {internal} outcomes was not a list", stage="lines")
            groups: dict[tuple[str, float], dict[str, int]] = {}
            for outcome in outcomes:
                if not isinstance(outcome, dict):
                    raise FailClosedError(f"Book {title} {internal} has a bad outcome", stage="lines")
                side = str(outcome.get("name", "")).strip().lower()
                if side not in {"over", "under"}:
                    raise FailClosedError(
                        f"Book {title} {internal} outcome side {outcome.get('name')!r} is not over/under",
                        stage="lines",
                    )
                player = str(outcome.get("description") or "").strip()
                if not player:
                    raise FailClosedError(
                        f"Book {title} {internal} outcome is missing a player description",
                        stage="lines",
                    )
                point = outcome.get("point")
                if isinstance(point, bool) or not isinstance(point, (int, float)) or float(point) <= 0:
                    raise FailClosedError(
                        f"Book {title} {internal} {player} is missing a line",
                        stage="lines",
                    )
                price = coerce_american(outcome.get("price"), where=f"{title} {player} {side}")
                slot = groups.setdefault((player, float(point)), {})
                if side in slot:
                    raise FailClosedError(
                        f"Duplicate {side} for {player} {point} at {title}",
                        stage="lines",
                    )
                slot[side] = price
            for (player, point), slot in groups.items():
                quotes.append(
                    {
                        "player_name": player,
                        "player_id": None,
                        "team": None,
                        "market": internal,
                        "line": point,
                        "book": title.strip(),
                        "over_odds_american": slot.get("over"),
                        "under_odds_american": slot.get("under"),
                        "event_id": resolved_event,
                        "pulled_at": pulled_at,
                    }
                )
    return quotes


def fetch_lines(
    *,
    week_id: str,
    season: int,
    out_path: Path,
    api_key: str | None = None,
    base_url: str | None = None,
    regions: str | None = None,
    bookmakers: str | None = None,
    markets: list[str] | None = None,
    max_events: int | None = None,
    replay: dict[str, Any] | None = None,
    transport: OddsTransport | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Pull multi-book QB passing props for one NFL week and write lines.json.

    Odds calls are limited to events whose commence_time falls inside that
    week's Thursday-through-Monday window. The week is not inferred from the
    API, and events outside the window are not stamped with this week_id.
    """
    require_identity(week_id, season, stage="lines")
    error_path = out_path.with_name("lines.error.json")
    clear_file(out_path)
    clear_file(error_path)
    try:
        window = resolve_week_window(week_id, season)
        moment = now or datetime.now(timezone.utc)
        generated_at = isoformat_z(moment)
        market_keys = list(markets or DEFAULT_MARKET_KEYS)
        unknown = [key for key in market_keys if key not in MARKET_MAP]
        if unknown:
            raise FailClosedError(
                f"Unknown odds markets {unknown}. Expected {list(MARKET_MAP)}.",
                stage="lines",
            )
        client = transport
        if client is None:
            if replay is not None:
                client = ReplayTransport(replay)
            else:
                key = api_key if api_key is not None else os.environ.get("ODDS_API_KEY", "")
                key = key.strip()
                if not key:
                    raise FailClosedError(
                        "ODDS_API_KEY is not set. Refusing to invent betting lines.",
                        stage="lines",
                    )
                root = (base_url or os.environ.get("ODDS_API_BASE_URL") or "https://api.the-odds-api.com/v4").strip()
                region = (regions or os.environ.get("ODDS_API_REGIONS") or "us").strip()
                books = bookmakers if bookmakers is not None else os.environ.get("ODDS_API_BOOKMAKERS")
                client = UrllibOddsTransport(
                    api_key=key,
                    base_url=root,
                    regions=region,
                    bookmakers=books.strip() if isinstance(books, str) and books.strip() else None,
                )
        events = client.list_events()
        if not events:
            raise FailClosedError(
                "Odds API returned no NFL events. Refusing to write lines.json.",
                stage="lines",
            )
        in_week = events_in_window(events, window)
        if not in_week:
            raise FailClosedError(
                f"No events commence inside {week_id} ({window.label}). "
                f"{len(events)} listed event(s) are outside that window. "
                "Refusing to stamp them with this week_id.",
                stage="lines",
            )
        if max_events is not None and len(in_week) > max_events:
            raise FailClosedError(
                f"{week_id} has {len(in_week)} events, above max_events {max_events}. "
                "Refusing a partial line board.",
                stage="lines",
            )
        quotes: list[dict[str, Any]] = []
        for event in in_week:
            event_id = event["id"]
            payload = client.event_odds(event_id, market_keys)
            quotes.extend(parse_event_quotes(payload, event_id=event_id, generated_at=generated_at))
        if not quotes:
            raise FailClosedError(
                "No QB passing quotes were returned. Refusing to write an empty lines.json. "
                "Check that the API plan includes player props and re-run the lines stage.",
                stage="lines",
            )
        quotes.sort(
            key=lambda quote: (
                quote["event_id"],
                quote["market"],
                quote["player_name"].casefold(),
                quote["book"].casefold(),
                float(quote["line"]),
            )
        )
        artifact = {
            "schema_version": "1.0",
            "week_id": week_id,
            "season": season,
            "generated_at": generated_at,
            "pulled_at": generated_at,
            "provider": PROVIDER,
            "quotes": quotes,
        }
        validate_artifact(artifact, "lines", now=moment)
        write_json(out_path, artifact)
        return artifact
    except FailClosedError as exc:
        write_stage_error(error_path, exc, week_id=week_id, season=season)
        raise


def load_replay(path: Path) -> dict[str, Any]:
    return read_json(path, stage="lines")
