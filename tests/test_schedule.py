import threading
from pathlib import Path

import pytest

from passing_props.errors import FailClosedError, StageFailure
from passing_props.schedule import StageResult, run_pipeline


def test_research_and_lines_overlap_and_arbiter_is_last():
    research_started = threading.Event()
    lines_started = threading.Event()
    order = []

    def research():
        research_started.set()
        assert lines_started.wait(5), "lines did not start before research finished"
        order.append("research")
        return StageResult("research", Path("research.json"))

    def lines():
        lines_started.set()
        assert research_started.wait(5), "research did not start before lines finished"
        order.append("lines")
        return StageResult("lines", Path("lines.json"))

    def arbiter(research_result, lines_result):
        assert "research" in order and "lines" in order
        order.append("arbiter")
        assert research_result.name == "research"
        assert lines_result.name == "lines"
        return StageResult("arbiter", Path("slate.json"))

    result = run_pipeline(research=research, lines=lines, arbiter=arbiter)
    assert result.name == "arbiter"
    assert order[-1] == "arbiter"


def test_lines_failure_does_not_start_the_arbiter():
    called = {"arbiter": 0}

    def research():
        return StageResult("research", Path("research.json"))

    def lines():
        raise FailClosedError("odds API down", stage="lines")

    def arbiter(research_result, lines_result):
        called["arbiter"] += 1
        return StageResult("arbiter", Path("slate.json"))

    with pytest.raises(StageFailure, match="arbiter did not run"):
        run_pipeline(research=research, lines=lines, arbiter=arbiter)
    assert called["arbiter"] == 0


def test_research_failure_does_not_start_the_arbiter():
    def research():
        raise FailClosedError("rank table missing", stage="research")

    def lines():
        return StageResult("lines", Path("lines.json"))

    def arbiter(research_result, lines_result):
        raise AssertionError("arbiter started")

    with pytest.raises(StageFailure, match="research"):
        run_pipeline(research=research, lines=lines, arbiter=arbiter)
