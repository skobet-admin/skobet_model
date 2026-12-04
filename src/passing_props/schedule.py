"""Stage order for the passing-props pipeline.

Research and lines may run together. The arbiter starts only after both succeed.
This module is ordinary code. It is not a third model and it does not pass
messages between stages.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from passing_props.errors import StageFailure


@dataclass(frozen=True)
class StageResult:
    name: str
    path: Path


def run_pipeline(
    *,
    research: Callable[[], StageResult],
    lines: Callable[[], StageResult],
    arbiter: Callable[[StageResult, StageResult], StageResult],
) -> StageResult:
    failures: list[tuple[str, BaseException]] = []
    results: dict[str, StageResult] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            "research": pool.submit(research),
            "lines": pool.submit(lines),
        }
        for name in ("research", "lines"):
            try:
                results[name] = futures[name].result()
            except Exception as exc:
                failures.append((name, exc))
    if failures:
        raise StageFailure(failures)
    return arbiter(results["research"], results["lines"])
