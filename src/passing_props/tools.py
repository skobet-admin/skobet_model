"""The two tools of the Passing Research agent.

Tool A clusters an operator-supplied corpus. Tool B scores rank tables.
Neither tool browses, pulls odds, or calls a model.

Formulas below are labeled assumptions. docs/bot-prompts.md defines the
score ranges and lean labels, not the arithmetic.
"""

from __future__ import annotations

from typing import Any

from passing_props.errors import FailClosedError
from passing_props.files import read_json
from passing_props.validate import parse_timestamp, require_identity

MARKETS = ("pass_yards", "pass_tds", "completions")
LEANS = ("over", "under", "avoid", "unclear")
# Assumption: a weighted score at or beyond this absolute value becomes over/under.
LEAN_THRESHOLD = 0.15

# OpenAI-style tool definitions. Paths are not arguments: the model cannot
# point these tools at a different file.
RESEARCH_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "expert_consensus",
            "description": (
                "Cluster allowlisted expert takes for this week's QB passing props. "
                "Returns consensus_score in [-1, 1], lean, confidence, dissent, and takes. "
                "Does not browse and does not return betting lines except cited_line copied from a take."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["week_id", "season"],
                "properties": {
                    "week_id": {"type": "string"},
                    "season": {"type": "integer"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "matchup_delta",
            "description": (
                "Compute passer vs pass-defense matchup_score for every QB on the slate. "
                "Higher favors the over environment. Never sign-flip the stored score."
            ),
            "parameters": {
                "type": "object",
                "additionalProperties": False,
                "required": ["week_id", "season"],
                "properties": {
                    "week_id": {"type": "string"},
                    "season": {"type": "integer"},
                },
            },
        },
    },
]


def _require_week(arguments: dict[str, Any], *, week_id: str, season: int) -> None:
    if not isinstance(arguments, dict):
        raise FailClosedError("Tool arguments must be an object", stage="research")
    got_week = arguments.get("week_id")
    got_season = arguments.get("season")
    if got_week != week_id or got_season != season:
        raise FailClosedError(
            f"Tool week_id/season {got_week!r}/{got_season!r} does not match the run "
            f"{week_id}/{season}. Refusing to score a different week.",
            stage="research",
        )


def load_allowlist(path: Any) -> list[str]:
    data = read_json(path, stage="research")
    if data.get("configured") is not True:
        raise FailClosedError(
            f"Expert allowlist {path} is not configured. docs/bot-prompts.md does not name "
            "sources. Set configured=true and list 3 to 5 sources.",
            stage="research",
        )
    sources = data.get("sources")
    if not isinstance(sources, list) or not all(isinstance(item, str) and item.strip() for item in sources):
        raise FailClosedError("Allowlist sources must be non-empty strings", stage="research")
    if len(sources) != len(set(sources)):
        raise FailClosedError("Allowlist sources must be unique", stage="research")
    if not 3 <= len(sources) <= 5:
        raise FailClosedError(
            f"Allowlist must contain 3 to 5 sources; found {len(sources)}.",
            stage="research",
        )
    return list(sources)


def load_qb_slate(path: Any, *, week_id: str, season: int) -> list[dict[str, Any]]:
    data = read_json(path, stage="research")
    require_identity(str(data.get("week_id")), data.get("season"), stage="research")
    if data["week_id"] != week_id or data["season"] != season:
        raise FailClosedError(
            f"QB slate is {data['week_id']} season {data['season']}, not {week_id} season {season}.",
            stage="research",
        )
    rows = data.get("quarterbacks")
    if not isinstance(rows, list):
        raise FailClosedError("QB slate is missing quarterbacks", stage="research")
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise FailClosedError(f"quarterbacks[{index}] is not an object", stage="research")
        player_id = row.get("player_id")
        player_name = row.get("player_name")
        team = row.get("team")
        opponent = row.get("opponent")
        for label, value in (
            ("player_id", player_id),
            ("player_name", player_name),
            ("team", team),
            ("opponent", opponent),
        ):
            if not isinstance(value, str) or not value.strip():
                raise FailClosedError(
                    f"quarterbacks[{index}].{label} must be a non-empty string",
                    stage="research",
                )
        if player_id in seen:
            raise FailClosedError(f"Duplicate player_id {player_id} on the QB slate", stage="research")
        seen.add(player_id)
        markets = row.get("markets", ["pass_yards"])
        if not isinstance(markets, list) or not markets:
            raise FailClosedError(f"quarterbacks[{index}].markets must be a non-empty list", stage="research")
        for market in markets:
            if market not in MARKETS:
                raise FailClosedError(
                    f"quarterbacks[{index}] market {market!r} is outside QB passing props",
                    stage="research",
                )
        ordered = [market for market in MARKETS if market in set(markets)]
        if "pass_yards" not in ordered:
            ordered = ["pass_yards", *ordered]
        cleaned.append(
            {
                "player_id": player_id,
                "player_name": player_name.strip(),
                "team": team.strip(),
                "opponent": opponent.strip(),
                "markets": ordered,
            }
        )
    return cleaned


def load_rank_tables(path: Any) -> dict[str, Any]:
    data = read_json(path, stage="research")
    cleaned: dict[str, Any] = {}
    for key in ("qb_or_pass_offense", "pass_defense"):
        block = data.get(key)
        if not isinstance(block, dict):
            raise FailClosedError(f"Rank file is missing {key}", stage="research")
        name = block.get("name")
        ranks = block.get("ranks")
        if not isinstance(name, str) or not name.strip():
            raise FailClosedError(f"{key}.name must be a non-empty string", stage="research")
        if not isinstance(ranks, dict):
            raise FailClosedError(f"{key}.ranks must be an object", stage="research")
        parsed: dict[str, int] = {}
        for rank_key, rank_value in ranks.items():
            if not isinstance(rank_key, str) or not rank_key:
                raise FailClosedError(f"{key} has an empty rank key", stage="research")
            if isinstance(rank_value, bool) or not isinstance(rank_value, int) or rank_value < 1:
                raise FailClosedError(
                    f"{key} rank for {rank_key} must be an integer >= 1",
                    stage="research",
                )
            parsed[rank_key] = rank_value
        cleaned[key] = {"name": name.strip(), "ranks": parsed}
    return cleaned


def load_corpus(path: Any, allowlist: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    data = read_json(path, stage="research")
    raw_takes = data.get("takes")
    if not isinstance(raw_takes, list):
        raise FailClosedError("Expert corpus is missing a takes array", stage="research")
    kept: list[dict[str, Any]] = []
    notes: list[str] = []
    allowed = set(allowlist)
    for index, take in enumerate(raw_takes):
        if not isinstance(take, dict):
            raise FailClosedError(f"takes[{index}] is not an object", stage="research")
        source = take.get("source")
        if not isinstance(source, str) or not source:
            raise FailClosedError(f"takes[{index}].source is missing", stage="research")
        if source not in allowed:
            notes.append(f"Ignored take from {source}; not on the allowlist.")
            continue
        market = take.get("market")
        if market not in MARKETS:
            raise FailClosedError(
                f"takes[{index}] market {market!r} is outside QB passing props",
                stage="research",
            )
        lean = take.get("lean")
        if lean not in LEANS:
            raise FailClosedError(f"takes[{index}].lean {lean!r} is not a known lean", stage="research")
        player_id = take.get("player_id")
        if not isinstance(player_id, str) or not player_id:
            raise FailClosedError(f"takes[{index}].player_id is missing", stage="research")
        confidence = take.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise FailClosedError(f"takes[{index}].confidence must be a number", stage="research")
        if not 0 <= float(confidence) <= 1:
            raise FailClosedError(f"takes[{index}].confidence must be between 0 and 1", stage="research")
        cited = take.get("cited_line", None)
        if cited is not None and (isinstance(cited, bool) or not isinstance(cited, (int, float))):
            raise FailClosedError(f"takes[{index}].cited_line must be a number or null", stage="research")
        note = take.get("note")
        ref = take.get("ref")
        retrieved_at = take.get("retrieved_at")
        if not isinstance(note, str) or not note.strip():
            raise FailClosedError(f"takes[{index}].note is missing", stage="research")
        if not isinstance(ref, str) or not ref.strip():
            raise FailClosedError(f"takes[{index}].ref is missing", stage="research")
        parse_timestamp(str(retrieved_at), where=f"takes[{index}].retrieved_at", stage="research")
        kept.append(
            {
                "source": source,
                "player_id": player_id,
                "market": market,
                "lean": lean,
                "cited_line": None if cited is None else float(cited) if not isinstance(cited, int) else cited,
                "confidence": float(confidence),
                "note": note.strip(),
                "ref": ref.strip(),
                "retrieved_at": retrieved_at,
            }
        )
    kept.sort(key=lambda item: (item["player_id"], item["market"], item["source"], item["ref"]))
    return kept, notes


def _sign(lean: str) -> float:
    return {"over": 1.0, "under": -1.0, "avoid": 0.0}[lean]


def aggregate_takes(takes: list[dict[str, Any]]) -> dict[str, Any]:
    """Confidence-weighted consensus. Unclear and zero-confidence takes do not move the score."""
    public = [
        {
            "source": take["source"],
            "lean": take["lean"],
            "cited_line": take["cited_line"],
            "confidence": take["confidence"],
            "note": take["note"],
            "ref": take["ref"],
            "retrieved_at": take["retrieved_at"],
        }
        for take in takes
    ]
    weighted = [
        take for take in takes if take["lean"] != "unclear" and take["confidence"] > 0
    ]
    if not weighted:
        return {
            "consensus_score": None,
            "lean": "unclear" if takes else None,
            "confidence": None,
            "dissent_notes": _dissent(takes, None if not takes else "unclear"),
            "takes": public,
        }
    weight = sum(take["confidence"] for take in weighted)
    score = sum(_sign(take["lean"]) * take["confidence"] for take in weighted) / weight
    score = round(max(-1.0, min(1.0, score)), 4)
    leans = {take["lean"] for take in weighted}
    if leans == {"avoid"}:
        lean = "avoid"
    elif score >= LEAN_THRESHOLD:
        lean = "over"
    elif score <= -LEAN_THRESHOLD:
        lean = "under"
    else:
        lean = "unclear"
    if lean == "unclear":
        agreement = 0.5
    else:
        agreement = sum(take["confidence"] for take in weighted if take["lean"] == lean) / weight
    mean_confidence = weight / len(weighted)
    confidence = round(mean_confidence * agreement, 4)
    return {
        "consensus_score": score,
        "lean": lean,
        "confidence": confidence,
        "dissent_notes": _dissent(takes, lean),
        "takes": public,
    }


def _dissent(takes: list[dict[str, Any]], lean: str | None) -> str:
    if not takes:
        return "No allowlisted takes for this market."
    parts = []
    for take in takes:
        if lean in (None, "unclear") or take["lean"] != lean:
            parts.append(f"{take['source']} leans {take['lean']}")
    if not parts:
        return "No dissent."
    return "; ".join(parts)


def empty_expert() -> dict[str, Any]:
    return {
        "consensus_score": None,
        "lean": None,
        "confidence": None,
        "dissent_notes": "No allowlisted takes for this market.",
        "takes": [],
    }


def matchup_score(offense_rank: int, defense_rank: int) -> float:
    """Higher means a better over environment for the passer.

    Assumption: score = (pass_defense_rank - qb_or_offense_rank) / 31.
    Rank 1 is best. The stored score is never sign-flipped for an under.
    """
    return round((defense_rank - offense_rank) / 31, 4)


def build_matchup(offense_rank: int | None, defense_rank: int | None, *, player_name: str, team: str, opponent: str) -> dict[str, Any]:
    if offense_rank is None or defense_rank is None:
        missing = []
        if offense_rank is None:
            missing.append("passer rank")
        if defense_rank is None:
            missing.append("pass-defense rank")
        rationale = (
            f"{' and '.join(missing).capitalize()} is missing for {player_name}, "
            "so matchup_score is null and was not guessed."
        )
        return {
            "qb_or_offense_rank": offense_rank,
            "pass_defense_rank": defense_rank,
            "matchup_score": None,
            "rationale": rationale,
        }
    score = matchup_score(offense_rank, defense_rank)
    if score > 0:
        reading = "This is a better over environment for the passer."
    elif score < 0:
        reading = (
            "This is a tougher passing environment; the under is the matchup-friendly reading, "
            "and the stored matchup_score stays negative."
        )
    else:
        reading = "Ranks are even, so the matchup score does not lean over or under."
    rationale = (
        f"{player_name} ({team}) is rank {offense_rank} in the passer table against {opponent} "
        f"pass defense rank {defense_rank} (matchup_score {score:.4f}). {reading}"
    )
    return {
        "qb_or_offense_rank": offense_rank,
        "pass_defense_rank": defense_rank,
        "matchup_score": score,
        "rationale": rationale,
    }


def expert_consensus(
    arguments: dict[str, Any],
    *,
    week_id: str,
    season: int,
    allowlist: list[str],
    slate: list[dict[str, Any]],
    takes: list[dict[str, Any]],
    corpus_notes: list[str],
) -> dict[str, Any]:
    _require_week(arguments, week_id=week_id, season=season)
    by_player: dict[str, dict[str, list[dict[str, Any]]]] = {}
    notes = list(corpus_notes)
    slate_ids = {row["player_id"] for row in slate}
    for take in takes:
        if take["player_id"] not in slate_ids:
            notes.append(
                f"Ignored take for {take['player_id']}; that quarterback is not on the slate."
            )
            continue
        by_player.setdefault(take["player_id"], {}).setdefault(take["market"], []).append(take)

    players = []
    for row in slate:
        markets: dict[str, Any] = {}
        grouped = by_player.get(row["player_id"], {})
        wanted = list(row["markets"])
        for market in grouped:
            if market not in wanted:
                wanted.append(market)
        ordered = [market for market in MARKETS if market in set(wanted)]
        if "pass_yards" not in ordered:
            ordered.insert(0, "pass_yards")
        for market in ordered:
            bucket = grouped.get(market, [])
            if not bucket:
                notes.append(f"No allowlisted takes for {row['player_name']} {market}.")
                markets[market] = empty_expert()
            else:
                markets[market] = aggregate_takes(bucket)
        players.append({"player_id": row["player_id"], "markets": markets})
    # De-duplicate notes while keeping order.
    deduped: list[str] = []
    for note in notes:
        if note not in deduped:
            deduped.append(note)
    return {
        "week_id": week_id,
        "season": season,
        "sources_allowlist": list(allowlist),
        "players": players,
        "coverage_notes": deduped,
    }


def matchup_delta(
    arguments: dict[str, Any],
    *,
    week_id: str,
    season: int,
    slate: list[dict[str, Any]],
    ranks: dict[str, Any],
) -> dict[str, Any]:
    _require_week(arguments, week_id=week_id, season=season)
    offense = ranks["qb_or_pass_offense"]["ranks"]
    defense = ranks["pass_defense"]["ranks"]
    notes: list[str] = []
    players = []
    for row in slate:
        offense_rank = offense.get(row["player_id"])
        defense_rank = defense.get(row["opponent"])
        if offense_rank is None:
            notes.append(f"Missing passer rank for {row['player_id']}.")
        if defense_rank is None:
            notes.append(f"Missing pass-defense rank for opponent {row['opponent']}.")
        players.append(
            {
                "player_id": row["player_id"],
                "player_name": row["player_name"],
                "team": row["team"],
                "opponent": row["opponent"],
                "markets": list(row["markets"]),
                "matchup": build_matchup(
                    offense_rank,
                    defense_rank,
                    player_name=row["player_name"],
                    team=row["team"],
                    opponent=row["opponent"],
                ),
            }
        )
    if not players:
        notes.append("QB slate is empty.")
    return {
        "week_id": week_id,
        "season": season,
        "rank_tables": {
            "qb_or_pass_offense": ranks["qb_or_pass_offense"]["name"],
            "pass_defense": ranks["pass_defense"]["name"],
        },
        "players": players,
        "coverage_notes": notes,
    }
