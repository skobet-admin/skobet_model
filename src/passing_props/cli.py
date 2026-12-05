"""Command line for validate, lines, research, arbiter, and the scheduled run."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from passing_props.arbiter import run_arbiter
from passing_props.errors import FailClosedError, StageFailure
from passing_props.files import read_json
from passing_props.lines import fetch_lines, load_replay
from passing_props.prompts import check_prompts
from passing_props.research import run_research
from passing_props.schedule import StageResult, run_pipeline
from passing_props.validate import max_age_from_env, validate_artifact


def _print_error(exc: FailClosedError) -> None:
    print(f"error [{exc.stage}]: {exc}", file=sys.stderr)
    for detail in exc.details:
        print(f"  {detail}", file=sys.stderr)


def _week(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--week-id",
        required=True,
        help="NFL week such as 2026-W13 (regular-season Week 13, not an ISO week)",
    )
    parser.add_argument("--season", required=True, type=int)


def _research_inputs(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--qb-slate", required=True, type=Path)
    parser.add_argument("--ranks", required=True, type=Path)
    parser.add_argument("--corpus", required=True, type=Path)
    parser.add_argument("--allowlist", required=True, type=Path)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="passing-props")
    sub = parser.add_subparsers(dest="cmd", required=True)

    validate = sub.add_parser("validate", help="Fail closed unless an artifact matches its schema")
    validate.add_argument("kind", choices=["research", "lines", "slate", "error"])
    validate.add_argument("path", type=Path)
    validate.add_argument("--max-age-hours", type=float, default=None)

    check = sub.add_parser("check-prompts", help="Fail if prompt files drift from docs/bot-prompts.md")
    del check

    lines = sub.add_parser("lines", help="Deterministic odds pull. No model.")
    _week(lines)
    lines.add_argument("--out", required=True, type=Path)
    lines.add_argument("--replay", type=Path, help="Saved Odds API payload. Does not call the network.")
    lines.add_argument("--max-events", type=int, default=None)
    lines.add_argument(
        "--markets",
        default="player_pass_yds,player_pass_tds,player_pass_completions",
        help="Comma-separated Odds API market keys",
    )

    research = sub.add_parser("research", help="Passing Research agent. One model, two tools.")
    _week(research)
    _research_inputs(research)
    research.add_argument("--out", required=True, type=Path)

    arbiter = sub.add_parser("arbiter", help="Read research.json and lines.json only.")
    arbiter.add_argument("--research", required=True, type=Path)
    arbiter.add_argument("--lines", required=True, type=Path)
    arbiter.add_argument("--out-dir", required=True, type=Path)
    arbiter.add_argument("--max-age-hours", type=float, default=None)

    run = sub.add_parser("run", help="Research and lines in parallel, then the arbiter.")
    _week(run)
    _research_inputs(run)
    run.add_argument("--out-dir", required=True, type=Path)
    run.add_argument("--replay", type=Path)
    run.add_argument("--max-events", type=int, default=None)
    run.add_argument(
        "--markets",
        default="player_pass_yds,player_pass_tds,player_pass_completions",
    )
    run.add_argument("--max-age-hours", type=float, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.cmd == "validate":
            data = read_json(args.path, stage="validate")
            validate_artifact(
                data,
                args.kind,
                max_age_hours=max_age_from_env(args.max_age_hours),
            )
            print(f"ok {args.kind} {args.path}")
        elif args.cmd == "check-prompts":
            check_prompts()
            print("ok prompts match docs/bot-prompts.md")
        elif args.cmd == "lines":
            fetch_lines(
                week_id=args.week_id,
                season=args.season,
                out_path=args.out,
                markets=[item.strip() for item in args.markets.split(",") if item.strip()],
                max_events=args.max_events,
                replay=load_replay(args.replay) if args.replay else None,
            )
            print(f"ok lines {args.out}")
        elif args.cmd == "research":
            run_research(
                week_id=args.week_id,
                season=args.season,
                out_path=args.out,
                qb_slate_path=args.qb_slate,
                rank_tables_path=args.ranks,
                corpus_path=args.corpus,
                allowlist_path=args.allowlist,
            )
            print(f"ok research {args.out}")
        elif args.cmd == "arbiter":
            run_arbiter(
                research_path=args.research,
                lines_path=args.lines,
                out_dir=args.out_dir,
                max_age_hours=max_age_from_env(args.max_age_hours),
            )
            print(f"ok arbiter {args.out_dir / 'slate.json'}")
        elif args.cmd == "run":
            _run_all(args)
        else:
            parser.error(f"unknown command {args.cmd}")
    except FailClosedError as exc:
        _print_error(exc)
        return 2
    except StageFailure as exc:
        print(f"error [schedule]: {exc}", file=sys.stderr)
        for name, nested in exc.failures:
            if isinstance(nested, FailClosedError):
                _print_error(nested)
            else:
                print(f"error [{name}]: {nested}", file=sys.stderr)
        return 2
    return 0


def _run_all(args: argparse.Namespace) -> None:
    out = args.out_dir
    research_path = out / "research.json"
    lines_path = out / "lines.json"
    markets = [item.strip() for item in args.markets.split(",") if item.strip()]
    replay = load_replay(args.replay) if args.replay else None
    max_age = max_age_from_env(args.max_age_hours)

    def research() -> StageResult:
        run_research(
            week_id=args.week_id,
            season=args.season,
            out_path=research_path,
            qb_slate_path=args.qb_slate,
            rank_tables_path=args.ranks,
            corpus_path=args.corpus,
            allowlist_path=args.allowlist,
        )
        return StageResult("research", research_path)

    def lines() -> StageResult:
        fetch_lines(
            week_id=args.week_id,
            season=args.season,
            out_path=lines_path,
            markets=markets,
            max_events=args.max_events,
            replay=replay,
        )
        return StageResult("lines", lines_path)

    def arbiter(research_result: StageResult, lines_result: StageResult) -> StageResult:
        run_arbiter(
            research_path=research_result.path,
            lines_path=lines_result.path,
            out_dir=out,
            max_age_hours=max_age,
        )
        return StageResult("arbiter", out / "slate.json")

    run_pipeline(research=research, lines=lines, arbiter=arbiter)
    print(f"ok pipeline {out / 'slate.json'}")
