from passing_props.cli import main
from passing_props.prompts import PROMPT_FILES, check_prompts, prompt_fences_from_spec


def test_prompt_files_match_the_spec_exactly():
    check_prompts()
    fences = prompt_fences_from_spec()
    assert fences[1].lstrip().startswith("You are the Passing Research agent")
    assert fences[2].lstrip().startswith("You are the Arbiter")
    assert len(PROMPT_FILES) == 3


def test_check_prompts_cli():
    assert main(["check-prompts"]) == 0
