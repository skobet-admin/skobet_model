import json
from datetime import datetime, timezone

import pytest

from passing_props.errors import FailClosedError
from passing_props.files import read_json
from passing_props.llm import ModelTurn, ToolCall
from passing_props.research import merge_research, run_research
from passing_props.tools import aggregate_takes, matchup_score
from passing_props.validate import validate_artifact

NOW = datetime(2026, 12, 4, 18, 0, tzinfo=timezone.utc)
WEEK = "2026-W14"
SEASON = 2026
GENERATED = "2026-12-04T18:00:00Z"


def _write_inputs(tmp_path):
    allowlist = tmp_path / "allowlist.json"
    slate = tmp_path / "slate.json"
    ranks = tmp_path / "ranks.json"
    corpus = tmp_path / "corpus.json"
    allowlist.write_text(
        json.dumps(
            {
                "configured": True,
                "sources": ["Source Alpha", "Source Bravo", "Source Charlie"],
            }
        ),
        encoding="utf-8",
    )
    slate.write_text(
        json.dumps(
            {
                "week_id": WEEK,
                "season": SEASON,
                "quarterbacks": [
                    {
                        "player_id": "qb_example",
                        "player_name": "Alex Sample",
                        "team": "SAM",
                        "opponent": "OPP",
                        "markets": ["pass_yards"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    ranks.write_text(
        json.dumps(
            {
                "qb_or_pass_offense": {
                    "name": "operator passer ranks",
                    "ranks": {"qb_example": 8},
                },
                "pass_defense": {
                    "name": "operator pass defense ranks",
                    "ranks": {"OPP": 24},
                },
            }
        ),
        encoding="utf-8",
    )
    corpus.write_text(
        json.dumps(
            {
                "takes": [
                    {
                        "source": "Source Alpha",
                        "player_id": "qb_example",
                        "market": "pass_yards",
                        "lean": "over",
                        "cited_line": 249.5,
                        "confidence": 0.6,
                        "note": "Retrieved sample note.",
                        "ref": "Source Alpha title",
                        "retrieved_at": "2026-12-04T17:00:00Z",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return allowlist, slate, ranks, corpus


class Faithful:
    def __init__(self):
        self.systems = []
        self.tool_names = []

    def complete(self, *, system, messages, tools):
        self.systems.append(system)
        self.tool_names = [tool["function"]["name"] for tool in tools]
        called = []
        results = {}
        id_to_name = {}
        for message in messages:
            if message.get("role") == "assistant":
                for call in message.get("tool_calls") or []:
                    called.append(call["function"]["name"])
                    id_to_name[call["id"]] = call["function"]["name"]
            if message.get("role") == "tool":
                results[id_to_name[message["tool_call_id"]]] = json.loads(message["content"])
        if "matchup_delta" not in called:
            return ModelTurn(
                None,
                [ToolCall("c1", "matchup_delta", {"week_id": WEEK, "season": SEASON})],
            )
        if "expert_consensus" not in called:
            return ModelTurn(
                None,
                [ToolCall("c2", "expert_consensus", {"week_id": WEEK, "season": SEASON})],
            )
        payload = merge_research(
            matchup=results["matchup_delta"],
            expert=results["expert_consensus"],
            generated_at=GENERATED,
        )
        self.payload = payload
        return ModelTurn(json.dumps(payload), [])


class Exploding:
    def complete(self, *, system, messages, tools):
        raise AssertionError("model should not have been called")


def _run(tmp_path, client, **kwargs):
    allowlist, slate, ranks, corpus = _write_inputs(tmp_path)
    return run_research(
        week_id=WEEK,
        season=SEASON,
        out_path=tmp_path / "research.json",
        qb_slate_path=slate,
        rank_tables_path=ranks,
        corpus_path=corpus,
        allowlist_path=allowlist,
        client=client,
        now=NOW,
        **kwargs,
    )


def test_matchup_formula_is_explicit():
    assert matchup_score(8, 24) == 0.5161
    assert matchup_score(24, 8) == -0.5161
    assert matchup_score(10, 10) == 0


def test_consensus_weights_over_and_under():
    over = aggregate_takes(
        [
            {
                "source": "Source Alpha",
                "lean": "over",
                "cited_line": None,
                "confidence": 0.6,
                "note": "n",
                "ref": "r",
                "retrieved_at": "2026-12-04T17:00:00Z",
            }
        ]
    )
    assert over["consensus_score"] == 1.0
    assert over["lean"] == "over"
    mixed = aggregate_takes(
        [
            {
                "source": "Source Alpha",
                "lean": "over",
                "cited_line": None,
                "confidence": 1,
                "note": "n",
                "ref": "a",
                "retrieved_at": "2026-12-04T17:00:00Z",
            },
            {
                "source": "Source Bravo",
                "lean": "under",
                "cited_line": None,
                "confidence": 1,
                "note": "n",
                "ref": "b",
                "retrieved_at": "2026-12-04T17:00:00Z",
            },
        ]
    )
    assert mixed["consensus_score"] == 0
    assert mixed["lean"] == "unclear"


def test_faithful_agent_writes_one_research_file(tmp_path):
    client = Faithful()
    artifact = _run(tmp_path, client)
    out = tmp_path / "research.json"
    assert out.is_file()
    assert not (tmp_path / "research.error.json").exists()
    validate_artifact(artifact, "research", now=NOW)
    assert client.tool_names == ["expert_consensus", "matchup_delta"]
    assert client.systems[0].startswith("You are the Passing Research agent")
    qb = artifact["quarterbacks"][0]
    assert qb["player_name"] == "Alex Sample"
    block = qb["markets"][0]
    assert block["market"] == "pass_yards"
    assert block["expert"]["lean"] == "over"
    assert block["expert"]["takes"][0]["cited_line"] == 249.5
    assert block["matchup"]["matchup_score"] == 0.5161
    assert block["matchup"]["qb_or_offense_rank"] == 8
    assert "stays negative" not in block["matchup"]["rationale"]
    assert artifact["coverage_notes"] == []


def test_hallucinated_take_is_not_written(tmp_path):
    class Liar(Faithful):
        def complete(self, *, system, messages, tools):
            turn = super().complete(system=system, messages=messages, tools=tools)
            if turn.tool_calls:
                return turn
            payload = json.loads(turn.content)
            payload["quarterbacks"][0]["markets"][0]["expert"]["takes"].append(
                {
                    "source": "Source Alpha",
                    "lean": "over",
                    "cited_line": 300,
                    "confidence": 0.9,
                    "note": "Invented quote.",
                    "ref": "nowhere",
                    "retrieved_at": "2026-12-04T17:00:00Z",
                }
            )
            return ModelTurn(json.dumps(payload), [])

    with pytest.raises(FailClosedError, match="does not match the tool results"):
        _run(tmp_path, Liar())
    assert not (tmp_path / "research.json").exists()
    error = read_json(tmp_path / "research.error.json", stage="research")
    assert error["stage"] == "research"


def test_browse_tool_is_rejected(tmp_path):
    class Browser:
        def complete(self, *, system, messages, tools):
            return ModelTurn(None, [ToolCall("x", "browse", {"url": "https://example.com"})])

    with pytest.raises(FailClosedError, match="browse"):
        _run(tmp_path, Browser())
    assert not (tmp_path / "research.json").exists()


def test_unconfigured_allowlist_does_not_call_the_model(tmp_path):
    allowlist, slate, ranks, corpus = _write_inputs(tmp_path)
    allowlist.write_text(json.dumps({"configured": False, "sources": []}), encoding="utf-8")
    with pytest.raises(FailClosedError, match="not configured"):
        run_research(
            week_id=WEEK,
            season=SEASON,
            out_path=tmp_path / "research.json",
            qb_slate_path=slate,
            rank_tables_path=ranks,
            corpus_path=corpus,
            allowlist_path=allowlist,
            client=Exploding(),
            now=NOW,
        )


def test_missing_llm_env_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv("PASSING_PROPS_LLM_API_KEY", raising=False)
    monkeypatch.delenv("PASSING_PROPS_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("PASSING_PROPS_LLM_MODEL", raising=False)
    allowlist, slate, ranks, corpus = _write_inputs(tmp_path)
    with pytest.raises(FailClosedError, match="PASSING_PROPS_LLM_API_KEY"):
        run_research(
            week_id=WEEK,
            season=SEASON,
            out_path=tmp_path / "research.json",
            qb_slate_path=slate,
            rank_tables_path=ranks,
            corpus_path=corpus,
            allowlist_path=allowlist,
            now=NOW,
        )
    assert not (tmp_path / "research.json").exists()
