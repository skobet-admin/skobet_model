"""Arbiter: reads research.json and lines.json, then writes the slate.

Validation runs before the model is called. The model is given no tools.
A candidate whose price is not in lines.json is rejected and nothing is published.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from passing_props.errors import FailClosedError
from passing_props.files import clear_file, file_sha256, isoformat_z, read_json, write_json, write_text
from passing_props.llm import LLMClient, client_from_env
from passing_props.prompts import arbiter_system_prompt
from passing_props.validate import validate_artifact, write_stage_error

SUMMARY_SECTIONS = ("expert summary", "matchup summary", "combined slate")
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
ENVELOPE_KEYS = {"slate", "summary_markdown", "audio_script"}
SLATE_KEYS = (
    "schema_version",
    "week_id",
    "season",
    "generated_at",
    "inputs",
    "candidates",
    "passes",
    "rejected",
)
CANDIDATE_KEYS = (
    "rank",
    "player_name",
    "team",
    "opponent",
    "market",
    "side",
    "line",
    "book",
    "odds_american",
    "consensus_score",
    "matchup_score",
    "edge_proxy",
    "confidence",
    "conflicts",
    "rationale",
)


def _user_message(
    *,
    research_text: str,
    lines_text: str,
    research_hash: str,
    lines_hash: str,
) -> str:
    return (
        f"research.json sha256: {research_hash}\n"
        f"lines.json sha256: {lines_hash}\n\n"
        "Copy week_id and season from the inputs. The slate sample in your system prompt "
        "omits season; the schema requires it. Set inputs.research_hash and inputs.lines_hash "
        "to the digests above.\n"
        "Do not call tools. Use only the two JSON documents below.\n"
        "edge_proxy is a proxy versus implied probability, not proven EV. "
        "The runner does not supply a formula.\n\n"
        "Respond with one JSON object and nothing else, using these keys:\n"
        '{"slate": { ... }, "summary_markdown": "...", "audio_script": "..." or null}\n'
        "summary_markdown needs three sections: Expert summary, Matchup summary, Combined slate.\n\n"
        "research.json:\n"
        f"{research_text}\n\n"
        "lines.json:\n"
        f"{lines_text}\n"
    )


def _parse_envelope(content: str | None) -> dict[str, Any]:
    if content is None or not content.strip():
        raise FailClosedError("Arbiter returned no JSON", stage="arbiter")
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) < 3 or not lines[-1].startswith("```"):
            raise FailClosedError(
                "Arbiter wrapped output in an unreadable fence. Expected one JSON object.",
                stage="arbiter",
            )
        text = "\n".join(lines[1:-1]).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FailClosedError(f"Arbiter output is not JSON: {exc}", stage="arbiter") from None
    if not isinstance(data, dict):
        raise FailClosedError("Arbiter output must be a JSON object", stage="arbiter")
    extra = set(data) - ENVELOPE_KEYS
    if extra or "slate" not in data or "summary_markdown" not in data:
        raise FailClosedError(
            "Arbiter output must be an object with slate, summary_markdown, and optional audio_script. "
            "The system prompt lists three outputs and does not define this envelope; "
            "the runner requires it so files can be written without scraping prose.",
            stage="arbiter",
            details=[f"keys={sorted(data)}"],
        )
    if not isinstance(data["slate"], dict):
        raise FailClosedError("Arbiter slate must be a JSON object", stage="arbiter")
    if not isinstance(data["summary_markdown"], str) or not data["summary_markdown"].strip():
        raise FailClosedError("Arbiter summary_markdown is empty", stage="arbiter")
    return data


def _num_eq(left: Any, right: Any, tol: float = 1e-4) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    if not isinstance(left, (int, float)) or not isinstance(right, (int, float)):
        return False
    return abs(float(left) - float(right)) <= tol


def _names_match(left: str, right: str) -> bool:
    return left.strip().casefold() == right.strip().casefold()


def ground_slate(
    slate: dict[str, Any],
    research: dict[str, Any],
    lines: dict[str, Any],
    *,
    research_hash: str,
    lines_hash: str,
) -> None:
    """Reject a slate that cites a price or score that is not in the inputs."""
    if slate["week_id"] != research["week_id"] or slate["week_id"] != lines["week_id"]:
        raise FailClosedError(
            "slate week_id does not match research.json and lines.json",
            stage="arbiter",
        )
    if slate["season"] != research["season"] or slate["season"] != lines["season"]:
        raise FailClosedError("slate season does not match the inputs", stage="arbiter")
    inputs = slate["inputs"]
    if inputs["research_hash"] != research_hash or inputs["lines_hash"] != lines_hash:
        raise FailClosedError(
            "slate input hashes do not match the files on disk",
            stage="arbiter",
            details=[
                f"research_hash expected {research_hash}",
                f"lines_hash expected {lines_hash}",
            ],
        )
    for candidate in slate["candidates"]:
        _ground_candidate(candidate, research, lines)


def _ground_candidate(
    candidate: dict[str, Any],
    research: dict[str, Any],
    lines: dict[str, Any],
) -> None:
    label = f"rank {candidate.get('rank')} {candidate.get('player_name')}"
    matches = [
        qb
        for qb in research["quarterbacks"]
        if _names_match(qb["player_name"], str(candidate.get("player_name", "")))
    ]
    if len(matches) != 1:
        raise FailClosedError(
            f"{label} does not match exactly one quarterback in research.json",
            stage="arbiter",
        )
    qb = matches[0]
    if candidate["team"] != qb["team"] or candidate["opponent"] != qb["opponent"]:
        raise FailClosedError(
            f"{label} team/opponent does not match research.json",
            stage="arbiter",
        )
    blocks = [block for block in qb["markets"] if block["market"] == candidate["market"]]
    if len(blocks) != 1:
        raise FailClosedError(
            f"{label} market {candidate['market']} is not in research.json",
            stage="arbiter",
        )
    block = blocks[0]
    # edge_proxy is intentionally not recomputed: the prompt does not define the formula.
    if not _num_eq(block["expert"]["consensus_score"], candidate["consensus_score"]):
        raise FailClosedError(f"{label} consensus_score is not the research value", stage="arbiter")
    if not _num_eq(block["matchup"]["matchup_score"], candidate["matchup_score"]):
        raise FailClosedError(f"{label} matchup_score is not the research value", stage="arbiter")
    odds_key = "over_odds_american" if candidate["side"] == "over" else "under_odds_american"
    for quote in lines["quotes"]:
        if quote["market"] != candidate["market"] or quote["book"] != candidate["book"]:
            continue
        if abs(float(quote["line"]) - float(candidate["line"])) > 1e-6:
            continue
        if not _names_match(quote["player_name"], qb["player_name"]):
            continue
        if quote.get("player_id") and quote["player_id"] != qb["player_id"]:
            continue
        if quote.get(odds_key) != candidate["odds_american"]:
            continue
        return
    raise FailClosedError(
        f"{label} {candidate['side']} {candidate['line']} at {candidate['book']} "
        f"{candidate['odds_american']} is not in lines.json",
        stage="arbiter",
    )


def validate_summary(summary: str) -> None:
    folded = summary.casefold()
    missing = [name for name in SUMMARY_SECTIONS if name not in folded]
    if missing:
        raise FailClosedError(
            "Combined summary is missing required sections",
            stage="arbiter",
            details=[f"missing {name}" for name in missing],
        )


def validate_audio(audio: str | None) -> str | None:
    if audio is None:
        return None
    if not isinstance(audio, str):
        raise FailClosedError("audio_script must be a string or null", stage="arbiter")
    text = audio.strip()
    if not text:
        return None
    if URL_RE.search(text):
        raise FailClosedError("Audio script contains a URL", stage="arbiter")
    if "{" in text or "}" in text:
        raise FailClosedError("Audio script contains JSON", stage="arbiter")
    return text


def _order_slate(slate: dict[str, Any]) -> dict[str, Any]:
    candidates = []
    for row in slate["candidates"]:
        candidates.append({key: row[key] for key in CANDIDATE_KEYS})
    ordered = {key: slate[key] for key in SLATE_KEYS}
    ordered["candidates"] = candidates
    return ordered


def run_arbiter(
    *,
    research_path: Path,
    lines_path: Path,
    out_dir: Path,
    client: LLMClient | None = None,
    max_age_hours: float | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate inputs, then ask the model for a slate. Publish only if it grounds."""
    slate_path = out_dir / "slate.json"
    summary_path = out_dir / "summary.md"
    audio_path = out_dir / "audio_script.txt"
    error_path = out_dir / "arbiter.error.json"
    for path in (slate_path, summary_path, audio_path, error_path):
        clear_file(path)
    week_id: str | None = None
    season: int | None = None
    try:
        moment = now or datetime.now(timezone.utc)
        research = read_json(research_path, stage="arbiter")
        validate_artifact(research, "research", max_age_hours=max_age_hours, now=moment)
        week_id = research["week_id"]
        season = research["season"]
        lines = read_json(lines_path, stage="arbiter")
        validate_artifact(lines, "lines", max_age_hours=max_age_hours, now=moment)
        if research["week_id"] != lines["week_id"] or research["season"] != lines["season"]:
            raise FailClosedError(
                "research.json and lines.json disagree on week_id or season. "
                "Re-run the stage that is wrong. The arbiter will not guess.",
                stage="arbiter",
            )
        research_hash = file_sha256(research_path)
        lines_hash = file_sha256(lines_path)
        model = client or client_from_env()
        research_text = research_path.read_text(encoding="utf-8")
        lines_text = lines_path.read_text(encoding="utf-8")
        turn = model.complete(
            system=arbiter_system_prompt(),
            messages=[
                {
                    "role": "user",
                    "content": _user_message(
                        research_text=research_text,
                        lines_text=lines_text,
                        research_hash=research_hash,
                        lines_hash=lines_hash,
                    ),
                }
            ],
            tools=None,
        )
        if turn.tool_calls:
            names = ", ".join(call.name for call in turn.tool_calls)
            raise FailClosedError(
                f"Arbiter attempted to call tools ({names}). This stage only reads the two artifacts.",
                stage="arbiter",
            )
        envelope = _parse_envelope(turn.content)
        slate = envelope["slate"]
        validate_artifact(slate, "slate", now=moment)
        ground_slate(
            slate,
            research,
            lines,
            research_hash=research_hash,
            lines_hash=lines_hash,
        )
        validate_summary(envelope["summary_markdown"])
        audio = validate_audio(envelope.get("audio_script"))
        ordered = _order_slate(slate)
        write_json(slate_path, ordered)
        write_text(summary_path, envelope["summary_markdown"])
        if audio is not None:
            write_text(audio_path, audio)
        return {
            "slate": ordered,
            "summary_markdown": envelope["summary_markdown"],
            "audio_script": audio,
        }
    except FailClosedError as exc:
        for path in (slate_path, summary_path, audio_path):
            clear_file(path)
        write_stage_error(error_path, exc, week_id=week_id, season=season)
        raise
