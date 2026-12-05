import io
import json
import urllib.error
from datetime import datetime, timezone

import pytest

from passing_props.errors import FailClosedError
from passing_props.files import read_json
from passing_props.lines import UrllibOddsTransport, coerce_american, fetch_lines
from passing_props.validate import validate_artifact

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)


def test_replay_writes_multi_book_passing_quotes_only(tmp_path, fixtures):
    out = tmp_path / "lines.json"
    replay = read_json(fixtures / "odds_replay.json", stage="lines")
    artifact = fetch_lines(
        week_id="2026-W13",
        season=2026,
        out_path=out,
        replay=replay,
        now=NOW,
    )
    validate_artifact(artifact, "lines", now=NOW)
    markets = {quote["market"] for quote in artifact["quotes"]}
    assert markets == {"pass_yards", "pass_tds"}
    assert [quote["book"] for quote in artifact["quotes"] if quote["market"] == "pass_yards"] == [
        "DraftKings",
        "FanDuel",
    ]
    yards = next(quote for quote in artifact["quotes"] if quote["book"] == "DraftKings" and quote["market"] == "pass_yards")
    assert yards["line"] == 249.5
    assert yards["over_odds_american"] == -115
    assert yards["under_odds_american"] == -105
    assert yards["player_id"] is None
    assert artifact["season"] == 2026
    assert artifact["generated_at"] == "2026-12-04T18:00:00Z"
    assert artifact["provider"] == "the-odds-api"
    text = out.read_text(encoding="utf-8")
    assert "Riley Receiver" not in text
    assert "player_reception_yds" not in text


def test_cli_replay(tmp_path, fixtures):
    from passing_props.cli import main

    out = tmp_path / "lines.json"
    code = main(
        [
            "lines",
            "--week-id",
            "2026-W13",
            "--season",
            "2026",
            "--out",
            str(out),
            "--replay",
            str(fixtures / "odds_replay.json"),
        ]
    )
    assert code == 0
    assert out.is_file()
    saved = read_json(out, stage="lines")
    assert len(saved["quotes"]) == 3


def test_missing_api_key_does_not_invent_lines(tmp_path, monkeypatch):
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    out = tmp_path / "lines.json"
    with pytest.raises(FailClosedError, match="ODDS_API_KEY") as caught:
        fetch_lines(week_id="2026-W14", season=2026, out_path=out, now=NOW)
    assert not out.exists()
    error = read_json(tmp_path / "lines.error.json", stage="lines")
    validate_artifact(error, "error", now=datetime.now(timezone.utc))
    assert error["stage"] == "lines"
    assert "ODDS_API_KEY" in error["error"]
    assert caught.value.stage == "lines"


def test_empty_events_fail_closed(tmp_path):
    class Empty:
        def list_events(self):
            return []

        def event_odds(self, event_id, markets):
            raise AssertionError("no event should be priced")

    out = tmp_path / "lines.json"
    with pytest.raises(FailClosedError, match="no NFL events"):
        fetch_lines(
            week_id="2026-W14",
            season=2026,
            out_path=out,
            transport=Empty(),
            now=NOW,
        )
    assert not out.exists()


def test_partial_event_cap_fails_closed(tmp_path, fixtures):
    replay = read_json(fixtures / "odds_replay.json", stage="lines")

    class TwoEvents:
        def __init__(self):
            self.odds_calls = []

        def list_events(self):
            return [
                {"id": "evt_sample", "commence_time": "2026-12-06T18:00:00Z"},
                {"id": "evt_other", "commence_time": "2026-12-07T18:00:00Z"},
            ]

        def event_odds(self, event_id, markets):
            self.odds_calls.append(event_id)
            return replay["odds"]["evt_sample"]

    transport = TwoEvents()
    with pytest.raises(FailClosedError, match="partial line board"):
        fetch_lines(
            week_id="2026-W13",
            season=2026,
            out_path=tmp_path / "lines.json",
            transport=transport,
            max_events=1,
            now=NOW,
        )
    assert transport.odds_calls == []


def test_decimal_price_is_not_converted(tmp_path):
    class DecimalPrice:
        def list_events(self):
            return [{"id": "evt_sample", "commence_time": "2026-12-06T18:00:00Z"}]

        def event_odds(self, event_id, markets):
            return {
                "id": event_id,
                "bookmakers": [
                    {
                        "title": "DraftKings",
                        "last_update": "2026-12-04T18:00:00Z",
                        "markets": [
                            {
                                "key": "player_pass_yds",
                                "outcomes": [
                                    {"name": "Over", "description": "Alex Sample", "price": 1.87, "point": 249.5},
                                    {"name": "Under", "description": "Alex Sample", "price": -105, "point": 249.5},
                                ],
                            }
                        ],
                    }
                ],
            }

    with pytest.raises(FailClosedError, match="Refusing to convert"):
        fetch_lines(
            week_id="2026-W13",
            season=2026,
            out_path=tmp_path / "lines.json",
            transport=DecimalPrice(),
            now=NOW,
        )


def test_http_error_redacts_the_key():
    secret = "super-secret-key"

    def opener(request, timeout=0):
        raise urllib.error.HTTPError(
            url=request.full_url,
            code=401,
            msg="unauthorized",
            hdrs=None,
            fp=io.BytesIO(json.dumps({"message": f"bad {secret}"}).encode()),
        )

    transport = UrllibOddsTransport(
        api_key=secret,
        base_url="https://api.the-odds-api.com/v4",
        regions="us",
        opener=opener,
    )
    with pytest.raises(FailClosedError, match="HTTP 401") as caught:
        transport.list_events()
    blob = str(caught.value) + " ".join(caught.value.details)
    assert secret not in blob
    assert "REDACTED" in blob


def test_only_the_requested_nfl_week_is_fetched(tmp_path, fixtures):
    odds = read_json(fixtures / "odds_replay.json", stage="lines")["odds"]["evt_sample"]

    class TwoWeeks:
        def __init__(self):
            self.odds_calls = []

        def list_events(self):
            return [
                {"id": "evt_w13", "commence_time": "2026-12-06T18:00:00Z"},
                {"id": "evt_w14", "commence_time": "2026-12-13T18:00:00Z"},
            ]

        def event_odds(self, event_id, markets):
            self.odds_calls.append(event_id)
            payload = json.loads(json.dumps(odds))
            payload["id"] = event_id
            return payload

    transport = TwoWeeks()
    artifact = fetch_lines(
        week_id="2026-W13",
        season=2026,
        out_path=tmp_path / "lines.json",
        transport=transport,
        now=NOW,
    )
    assert transport.odds_calls == ["evt_w13"]
    assert {quote["event_id"] for quote in artifact["quotes"]} == {"evt_w13"}
    assert artifact["week_id"] == "2026-W13"


def test_missing_commence_time_does_not_fetch_odds(tmp_path):
    class Blank:
        def __init__(self):
            self.odds_calls = []

        def list_events(self):
            return [
                {"id": "evt_blank"},
                {"id": "evt_w13", "commence_time": "2026-12-06T18:00:00Z"},
            ]

        def event_odds(self, event_id, markets):
            self.odds_calls.append(event_id)
            raise AssertionError("odds should not be requested")

    transport = Blank()
    with pytest.raises(FailClosedError, match="no commence_time"):
        fetch_lines(
            week_id="2026-W13",
            season=2026,
            out_path=tmp_path / "lines.json",
            transport=transport,
            now=NOW,
        )
    assert transport.odds_calls == []


def test_unknown_season_does_not_call_the_api(tmp_path):
    class Boom:
        def list_events(self):
            raise AssertionError("events should not be listed")

        def event_odds(self, event_id, markets):
            raise AssertionError("odds should not be requested")

    with pytest.raises(FailClosedError, match="week-1 Thursday"):
        fetch_lines(
            week_id="2031-W01",
            season=2031,
            out_path=tmp_path / "lines.json",
            transport=Boom(),
            now=NOW,
        )


def test_iso_week_number_is_rejected_before_the_api(tmp_path):
    class Boom:
        def list_events(self):
            raise AssertionError("events should not be listed")

        def event_odds(self, event_id, markets):
            raise AssertionError("odds should not be requested")

    with pytest.raises(FailClosedError, match="not an NFL week"):
        fetch_lines(
            week_id="2026-W49",
            season=2026,
            out_path=tmp_path / "lines.json",
            transport=Boom(),
            now=NOW,
        )


def test_coerce_american_rejects_the_gap_between_prices():
    with pytest.raises(FailClosedError):
        coerce_american(-110 + 50, where="test")
    assert coerce_american(-115, where="test") == -115
    assert coerce_american(100, where="test") == 100
