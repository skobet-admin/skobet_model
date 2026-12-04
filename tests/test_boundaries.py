import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src" / "passing_props"


def imported(name: str) -> set[str]:
    tree = ast.parse((PACKAGE / name).read_text(encoding="utf-8"))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                modules.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


def test_lines_job_does_not_import_a_model():
    modules = imported("lines.py")
    banned = {"passing_props.llm", "passing_props.research", "passing_props.arbiter", "openai", "anthropic"}
    assert modules.isdisjoint(banned)
    text = (PACKAGE / "lines.py").read_text(encoding="utf-8").casefold()
    assert "chat/completions" not in text
    assert "openai" not in text


def test_research_does_not_import_lines_or_arbiter():
    modules = imported("research.py")
    assert "passing_props.lines" not in modules
    assert "passing_props.arbiter" not in modules


def test_arbiter_does_not_import_research_tools_or_the_lines_client():
    modules = imported("arbiter.py")
    assert "passing_props.tools" not in modules
    assert "passing_props.lines" not in modules
    assert "passing_props.research" not in modules


def test_schedule_is_not_a_model():
    modules = imported("schedule.py")
    assert "passing_props.llm" not in modules
