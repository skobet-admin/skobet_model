import json
import shutil
from datetime import datetime, timedelta, timezone

import pytest

from passing_props.arbiter import run_arbiter
from passing_props.errors import FailClosedError
from passing_props.files import file_sha256, read_json
from passing_props.llm import ModelTurn, ToolCall
from passing_props.validate import validate_artifact

NOW = datetime(2026, 12, 4, 19, 0, tzinfo=timezone.utc)


class Boom:
    def complete(self, *, system, messages, tools):
        raise AssertionError("model should not have been called")


def _copy_inputs(tmp_path, fixtures):
    research = tmp_path / "research.json"
    lines = tmp_path / "lines.json"
    shutil.copy(fixtures / "research.valid.json", research)
    shutil.copy(fixtures / "lines.valid.json", lines)
    return research, lines


def _slate(research_hash, lines_hash, **changes):
    slate = {
        "schema_version": "1.0",
        "week_id": "2026-W14",
        "season": 2026,
        "generated_at": "2026-12-04T19:00:00Z",
        "inputs": {"research_hash": research_hash, "lines_hash": lines_hash},
        "candidates": [
            {
                "rank": 1,
                "player_name": "Alex Sample",
                "team": "SAM",
                "opponent": "OPP",
                "market": "pass_yards",
                "side": "over",
                "line": 249.5,
                "book": "DraftKings",
                "odds_american": -115,
                "consensus_score": 0.5,
                "matchup_score": 0.5161,
                "edge_proxy": 0.02,
                "confidence": 0.4,
                "conflicts": [],
                "rationale": "Experts and the matchup both lean over at the DraftKings price in lines.json.",
            }
        ],
        "passes": [],
        "rejected": [],
    }
    slate.update(changes)
    return slate


SUMMARY = """\
## Expert summary
Source Alpha leans over on Alex Sample pass yards.

## Matchup summary
Passer rank 8 versus pass defense rank 24 is a better over environment.

## Combined slate
The top lean is Alex Sample over 249.5 at DraftKings. Nothing was skipped for a conflict.

Not betting advice.
"""

AUDIO = (
    "Alex Sample's expert notes lean over on passing yards. "
    "The matchup against the pass defense is a better over environment. "
    "The combined lean is the over at DraftKings, and this is only a proxy."
)


class Grounded:
    def __init__(self, research_hash, lines_hash, *, audio=AUDIO, summary=SUMMARY, slate_changes=None, tool_calls=None):
        self.research_hash = research_hash
        self.lines_hash = lines_hash
        self.audio = audio
        self.summary = summary
        self.slate_changes = slate_changes or {}
        self.tool_calls = tool_calls or []
        self.tools = "unset"
        self.system = ""
        self.user = ""

    def complete(self, *, system, messages, tools):
        self.system = system
        self.tools = tools
        self.user = messages[0]["content"]
        if self.tool_calls:
            return ModelTurn("nope", self.tool_calls)
        body = {
            "slate": _slate(self.research_hash, self.lines_hash, **self.slate_changes),
            "summary_markdown": self.summary,
            "audio_script": self.audio,
        }
        return ModelTurn(json.dumps(body), [])


def test_validation_failure_does_not_call_the_model(tmp_path, fixtures):
    research, _lines = _copy_inputs(tmp_path, fixtures)
    missing = tmp_path / "no-lines.json"
    with pytest.raises(FailClosedError, match="Missing artifact"):
        run_arbiter(
            research_path=research,
            lines_path=missing,
            out_dir=tmp_path / "out",
            client=Boom(),
            now=NOW,
        )
    assert not (tmp_path / "out" / "slate.json").exists()


def test_week_mismatch_does_not_call_the_model(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)
    payload = read_json(lines, stage="test")
    payload["week_id"] = "2026-W15"
    lines.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(FailClosedError, match="disagree"):
        run_arbiter(
            research_path=research,
            lines_path=lines,
            out_dir=tmp_path / "out",
            client=Boom(),
            now=NOW,
        )


def test_stale_lines_do_not_call_the_model(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)
    with pytest.raises(FailClosedError, match="stale"):
        run_arbiter(
            research_path=research,
            lines_path=lines,
            out_dir=tmp_path / "out",
            client=Boom(),
            max_age_hours=1,
            now=NOW + timedelta(days=3),
        )


def test_grounded_slate_summary_and_audio(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)
    client = Grounded(file_sha256(research), file_sha256(lines))
    out = tmp_path / "out"
    result = run_arbiter(
        research_path=research,
        lines_path=lines,
        out_dir=out,
        client=client,
        now=NOW,
    )
    assert client.tools is None
    assert client.system.startswith("You are the Arbiter for NFL QB passing props.")
    assert file_sha256(research) in client.user
    assert file_sha256(lines) in client.user
    slate = read_json(out / "slate.json", stage="arbiter")
    validate_artifact(slate, "slate", now=NOW)
    summary = (out / "summary.md").read_text(encoding="utf-8").casefold()
    assert "expert summary" in summary
    assert "matchup summary" in summary
    assert "combined slate" in summary
    audio = (out / "audio_script.txt").read_text(encoding="utf-8")
    assert "http" not in audio.casefold()
    assert result["audio_script"]
    assert not (out / "arbiter.error.json").exists()


def test_invented_line_is_not_published(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)

    class Invent(Grounded):
        def complete(self, *, system, messages, tools):
            turn = super().complete(system=system, messages=messages, tools=tools)
            body = json.loads(turn.content)
            body["slate"]["candidates"][0]["line"] = 999.5
            return ModelTurn(json.dumps(body), [])

    invented = Invent(file_sha256(research), file_sha256(lines))
    out = tmp_path / "out"
    with pytest.raises(FailClosedError, match="not in lines.json"):
        run_arbiter(
            research_path=research,
            lines_path=lines,
            out_dir=out,
            client=invented,
            now=NOW,
        )
    assert not (out / "slate.json").exists()
    assert not (out / "summary.md").exists()
    assert (out / "arbiter.error.json").is_file()


def test_arbiter_tool_call_fails_closed(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)
    client = Grounded(
        file_sha256(research),
        file_sha256(lines),
        tool_calls=[ToolCall("t", "expert_consensus", {})],
    )
    with pytest.raises(FailClosedError, match="tools"):
        run_arbiter(
            research_path=research,
            lines_path=lines,
            out_dir=tmp_path / "out",
            client=client,
            now=NOW,
        )


def test_audio_url_fails_closed(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)
    client = Grounded(
        file_sha256(research),
        file_sha256(lines),
        audio="See https://example.com for the card.",
    )
    out = tmp_path / "out"
    with pytest.raises(FailClosedError, match="URL"):
        run_arbiter(
            research_path=research,
            lines_path=lines,
            out_dir=out,
            client=client,
            now=NOW,
        )
    assert not (out / "slate.json").exists()


def test_summary_missing_a_section_fails_closed(tmp_path, fixtures):
    research, lines = _copy_inputs(tmp_path, fixtures)
    client = Grounded(
        file_sha256(research),
        file_sha256(lines),
        summary="## Expert summary\nOnly one section.\n",
    )
    with pytest.raises(FailClosedError, match="missing required sections"):
        run_arbiter(
            research_path=research,
            lines_path=lines,
            out_dir=tmp_path / "out",
            client=client,
            now=NOW,
        )
