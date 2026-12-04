import json
from datetime import datetime, timedelta, timezone

import pytest

from passing_props.errors import FailClosedError
from passing_props.files import read_json
from passing_props.validate import load_schema, validate_artifact

NOW = datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc)


def test_schemas_themselves_are_valid():
    for kind in ("research", "lines", "slate", "error"):
        schema = load_schema(kind)
        assert schema["$id"].endswith("/v1.0") or "v1.0" in schema["$id"]


def test_valid_fixtures_pass(fixtures):
    validate_artifact(read_json(fixtures / "research.valid.json", stage="validate"), "research", now=NOW)
    validate_artifact(read_json(fixtures / "lines.valid.json", stage="validate"), "lines", now=NOW)
    validate_artifact(read_json(fixtures / "slate.valid.json", stage="validate"), "slate", now=NOW)


def test_missing_file_fails_closed(tmp_path):
    with pytest.raises(FailClosedError, match="Missing artifact") as caught:
        read_json(tmp_path / "research.json", stage="validate")
    assert caught.value.stage == "validate"


def test_invalid_json_fails_closed(fixtures):
    with pytest.raises(FailClosedError, match="Invalid JSON"):
        read_json(fixtures / "not_json.txt", stage="validate")


def test_missing_week_id_fails_closed(fixtures):
    data = read_json(fixtures / "research.missing_week_id.json", stage="validate")
    with pytest.raises(FailClosedError, match="schema validation") as caught:
        validate_artifact(data, "research", now=NOW)
    assert any("week_id" in detail for detail in caught.value.details)


def test_lines_sample_without_season_fails_closed(fixtures):
    """The prompt sample omits season and generated_at. The schema does not."""
    data = read_json(fixtures / "lines.missing_season.json", stage="validate")
    with pytest.raises(FailClosedError, match="schema validation") as caught:
        validate_artifact(data, "lines", now=NOW)
    joined = " ".join(caught.value.details)
    assert "season" in joined
    assert "generated_at" in joined


def test_non_passing_market_fails_closed(fixtures):
    data = read_json(fixtures / "lines.valid.json", stage="validate")
    data["quotes"][0]["market"] = "rec_yards"
    with pytest.raises(FailClosedError, match="schema validation"):
        validate_artifact(data, "lines", now=NOW)


def test_quote_without_a_price_fails_closed(fixtures):
    data = read_json(fixtures / "lines.valid.json", stage="validate")
    data["quotes"][0]["over_odds_american"] = None
    data["quotes"][0]["under_odds_american"] = None
    with pytest.raises(FailClosedError, match="no American or decimal price"):
        validate_artifact(data, "lines", now=NOW)


def test_season_must_match_week_id(fixtures):
    data = read_json(fixtures / "research.valid.json", stage="validate")
    data["season"] = 2025
    with pytest.raises(FailClosedError, match="does not match week_id"):
        validate_artifact(data, "research", now=NOW)


def test_future_timestamp_fails_closed(fixtures):
    data = read_json(fixtures / "research.valid.json", stage="validate")
    data["generated_at"] = "2099-01-01T00:00:00Z"
    with pytest.raises(FailClosedError, match="in the future"):
        validate_artifact(data, "research", now=NOW)


def test_staleness_is_opt_in(fixtures):
    data = read_json(fixtures / "lines.valid.json", stage="validate")
    later = NOW + timedelta(days=5)
    validate_artifact(data, "lines", now=later)
    with pytest.raises(FailClosedError, match="stale"):
        validate_artifact(data, "lines", max_age_hours=1, now=later)


def test_duplicate_slate_ranks_fail(fixtures):
    data = read_json(fixtures / "slate.valid.json", stage="validate")
    data["candidates"].append(json.loads(json.dumps(data["candidates"][0])))
    data["candidates"][1]["rank"] = 1
    with pytest.raises(FailClosedError, match="duplicate rank"):
        validate_artifact(data, "slate", now=NOW)


def test_cli_validate_exit_codes(fixtures, capsys, monkeypatch):
    from passing_props.cli import main

    monkeypatch.delenv("PASSING_PROPS_MAX_AGE_HOURS", raising=False)
    assert main(["validate", "research", str(fixtures / "research.valid.json")]) == 0
    assert main(["validate", "lines", str(fixtures / "missing.json")]) == 2
    err = capsys.readouterr().err
    assert "Missing artifact" in err
