"""Passing Research agent: one model, two tools, one research.json.

The model must call expert_consensus and matchup_delta. The file is accepted
only when it matches those tool payloads. This stage does not pull odds and
does not call the Arbiter.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from passing_props.errors import FailClosedError
from passing_props.files import clear_file, isoformat_z, write_json
from passing_props.llm import LLMClient, ModelTurn, client_from_env
from passing_props.prompts import research_system_prompt
from passing_props.tools import (
    MARKETS,
    RESEARCH_TOOLS,
    empty_expert,
    expert_consensus,
    load_allowlist,
    load_corpus,
    load_qb_slate,
    load_rank_tables,
    matchup_delta,
)
from passing_props.validate import require_identity, validate_artifact, write_stage_error

MAX_TOOL_ROUNDS = 6
ALLOWED_TOOLS = {"expert_consensus", "matchup_delta"}


def merge_research(
    *,
    matchup: dict[str, Any],
    expert: dict[str, Any],
    generated_at: str,
) -> dict[str, Any]:
    """Stitch the two tool payloads into research.json. Adds no facts."""
    if matchup.get("week_id") != expert.get("week_id") or matchup.get("season") != expert.get("season"):
        raise FailClosedError(
            "Expert and matchup tools returned different week_id or season.",
            stage="research",
        )
    expert_by_id = {row["player_id"]: row for row in expert["players"]}
    quarterbacks = []
    for row in matchup["players"]:
        expert_row = expert_by_id.get(row["player_id"])
        if expert_row is None:
            raise FailClosedError(
                f"Expert tool omitted {row['player_id']}, so coverage is incomplete.",
                stage="research",
            )
        expert_markets: dict[str, Any] = expert_row["markets"]
        names = list(row["markets"])
        for market in expert_markets:
            if market not in names:
                names.append(market)
        ordered = [market for market in MARKETS if market in set(names)]
        blocks = []
        for market in ordered:
            blocks.append(
                {
                    "market": market,
                    "expert": expert_markets.get(market) or empty_expert(),
                    "matchup": row["matchup"],
                }
            )
        quarterbacks.append(
            {
                "player_id": row["player_id"],
                "player_name": row["player_name"],
                "team": row["team"],
                "opponent": row["opponent"],
                "markets": blocks,
            }
        )
    notes: list[str] = []
    for note in [*matchup.get("coverage_notes", []), *expert.get("coverage_notes", [])]:
        if note not in notes:
            notes.append(note)
    return {
        "schema_version": "1.0",
        "week_id": matchup["week_id"],
        "season": matchup["season"],
        "generated_at": generated_at,
        "scope": "nfl_qb_passing_props",
        "sources_allowlist": list(expert["sources_allowlist"]),
        "rank_tables": {
            "qb_or_pass_offense": matchup["rank_tables"]["qb_or_pass_offense"],
            "pass_defense": matchup["rank_tables"]["pass_defense"],
        },
        "quarterbacks": quarterbacks,
        "coverage_notes": notes,
    }


def _user_message(*, week_id: str, season: int, generated_at: str) -> str:
    return (
        f"week_id: {week_id}\n"
        f"season: {season}\n"
        f"generated_at: {generated_at}\n\n"
        "Call matchup_delta and expert_consensus for this week_id and season.\n"
        "Then emit exactly one JSON object: research.json merged only from those tool results.\n"
        "Use the generated_at above. No markdown, no odds, no bets, no extra keys.\n"
    )


def _diff_paths(left: Any, right: Any, prefix: str = "") -> list[str]:
    if _both_numbers(left, right):
        if abs(float(left) - float(right)) > 1e-4:
            return [prefix or "(root)"]
        return []
    if type(left) is not type(right):
        return [prefix or "(root)"]
    if isinstance(left, dict):
        paths: list[str] = []
        for key in sorted(set(left) | set(right)):
            child = f"{prefix}.{key}" if prefix else str(key)
            if key not in left or key not in right:
                paths.append(child)
            else:
                paths.extend(_diff_paths(left[key], right[key], child))
        return paths
    if isinstance(left, list):
        paths = []
        if len(left) != len(right):
            paths.append(f"{prefix}.length" if prefix else "length")
        for index, (item, other) in enumerate(zip(left, right)):
            paths.extend(_diff_paths(item, other, f"{prefix}[{index}]"))
        return paths
    if left != right:
        return [prefix or "(root)"]
    return []


def _both_numbers(left: Any, right: Any) -> bool:
    return (
        isinstance(left, (int, float))
        and isinstance(right, (int, float))
        and not isinstance(left, bool)
        and not isinstance(right, bool)
    )


def _parse_model_json(content: str | None) -> dict[str, Any]:
    if content is None or not content.strip():
        raise FailClosedError("Research agent returned no JSON", stage="research")
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) < 3 or not lines[-1].startswith("```"):
            raise FailClosedError(
                "Research agent wrapped output in an unreadable fence. Expected one JSON object.",
                stage="research",
            )
        text = "\n".join(lines[1:-1]).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FailClosedError(
            f"Research agent output is not JSON: {exc}",
            stage="research",
        ) from None
    if not isinstance(data, dict):
        raise FailClosedError("Research agent output must be a JSON object", stage="research")
    return data


def _assistant_message(turn: ModelTurn) -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": turn.content or "",
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments)},
            }
            for call in turn.tool_calls
        ],
    }


def run_research(
    *,
    week_id: str,
    season: int,
    out_path: Path,
    qb_slate_path: Path,
    rank_tables_path: Path,
    corpus_path: Path,
    allowlist_path: Path,
    client: LLMClient | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Run the research agent. Writes research.json only after a faithful merge."""
    require_identity(week_id, season, stage="research")
    error_path = out_path.with_name("research.error.json")
    clear_file(out_path)
    clear_file(error_path)
    try:
        moment = now or datetime.now(timezone.utc)
        generated_at = isoformat_z(moment)
        allowlist = load_allowlist(allowlist_path)
        slate = load_qb_slate(qb_slate_path, week_id=week_id, season=season)
        ranks = load_rank_tables(rank_tables_path)
        takes, corpus_notes = load_corpus(corpus_path, allowlist)
        model = client or client_from_env()
        system = research_system_prompt()
        messages: list[dict[str, Any]] = [
            {
                "role": "user",
                "content": _user_message(week_id=week_id, season=season, generated_at=generated_at),
            }
        ]
        tool_results: dict[str, dict[str, Any]] = {}

        def dispatch(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
            if name == "expert_consensus":
                return expert_consensus(
                    arguments,
                    week_id=week_id,
                    season=season,
                    allowlist=allowlist,
                    slate=slate,
                    takes=takes,
                    corpus_notes=corpus_notes,
                )
            if name == "matchup_delta":
                return matchup_delta(
                    arguments,
                    week_id=week_id,
                    season=season,
                    slate=slate,
                    ranks=ranks,
                )
            raise FailClosedError(
                f"Research agent called {name!r}. Only expert_consensus and matchup_delta are allowed.",
                stage="research",
            )

        for _round in range(MAX_TOOL_ROUNDS):
            turn = model.complete(system=system, messages=messages, tools=RESEARCH_TOOLS)
            if turn.tool_calls:
                for call in turn.tool_calls:
                    if call.name not in ALLOWED_TOOLS:
                        raise FailClosedError(
                            f"Research agent called {call.name!r}. "
                            "Only expert_consensus and matchup_delta are allowed.",
                            stage="research",
                        )
                messages.append(_assistant_message(turn))
                for call in turn.tool_calls:
                    result = dispatch(call.name, call.arguments)
                    tool_results[call.name] = result
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "content": json.dumps(result),
                        }
                    )
                continue
            if "expert_consensus" not in tool_results or "matchup_delta" not in tool_results:
                raise FailClosedError(
                    "Research agent stopped without calling both expert_consensus and matchup_delta.",
                    stage="research",
                )
            produced = _parse_model_json(turn.content)
            expected = merge_research(
                matchup=tool_results["matchup_delta"],
                expert=tool_results["expert_consensus"],
                generated_at=generated_at,
            )
            drifted = _diff_paths(produced, expected)
            if drifted:
                raise FailClosedError(
                    "research.json does not match the tool results. Refusing to write it.",
                    stage="research",
                    details=drifted[:12],
                )
            validate_artifact(expected, "research", now=moment)
            write_json(out_path, expected)
            return expected
        raise FailClosedError(
            f"Research agent exceeded {MAX_TOOL_ROUNDS} tool rounds without a final research.json.",
            stage="research",
        )
    except FailClosedError as exc:
        write_stage_error(error_path, exc, week_id=week_id, season=season)
        raise
