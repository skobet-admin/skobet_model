"""Load the system prompts exactly as fenced in docs/bot-prompts.md."""

from __future__ import annotations

import re
from pathlib import Path

from passing_props.errors import FailClosedError
from passing_props.files import repo_root

PROMPT_FILES = {
    0: "orchestrator_system.txt",
    1: "passing_research_system.txt",
    2: "arbiter_system.txt",
}


def prompt_dir() -> Path:
    return repo_root() / "docs" / "prompts"


def prompt_fences_from_spec() -> list[str]:
    spec = repo_root() / "docs" / "bot-prompts.md"
    if not spec.is_file():
        raise FailClosedError(f"Missing spec: {spec}", stage="prompts")
    text = spec.read_text(encoding="utf-8")
    return re.findall(r"```text\n(.*?)```", text, flags=re.S)


def load_prompt_file(name: str) -> str:
    path = prompt_dir() / name
    if not path.is_file():
        raise FailClosedError(f"Missing prompt file: {path}", stage="prompts")
    return path.read_text(encoding="utf-8")


def check_prompts() -> None:
    """Fail if the prompt files drift from the fenced text in the spec."""
    fences = prompt_fences_from_spec()
    if len(fences) != len(PROMPT_FILES):
        raise FailClosedError(
            f"docs/bot-prompts.md has {len(fences)} ```text prompts; expected {len(PROMPT_FILES)}.",
            stage="prompts",
        )
    for index, name in PROMPT_FILES.items():
        on_disk = load_prompt_file(name).strip("\n")
        in_spec = fences[index].strip("\n")
        if on_disk != in_spec:
            raise FailClosedError(
                f"{name} does not match the fenced prompt in docs/bot-prompts.md",
                stage="prompts",
            )


def research_system_prompt() -> str:
    check_prompts()
    return load_prompt_file(PROMPT_FILES[1])


def arbiter_system_prompt() -> str:
    check_prompts()
    return load_prompt_file(PROMPT_FILES[2])
