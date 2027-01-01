from __future__ import annotations

import pytest

from newsweave.creator import candidate_miner, quality_judge
from newsweave.creator.clue_writer import build_clue_messages
from newsweave.creator.selector import default_v0_policy
from newsweave.prompts import PROMPT_NAMES, PromptError, load_prompt, render_prompt


def test_all_prompt_files_exist_and_are_non_empty():
    for name in PROMPT_NAMES:
        text = load_prompt(name)
        assert text.strip()
        assert "\x00" not in text


def test_clue_writer_template_renders_style_variables():
    rendered = render_prompt("clue_writer", max_words=12, paraphrase="high", tone="dry-witty")
    assert "at most 12 words" in rendered
    assert "high" in rendered
    assert "dry-witty" in rendered
    assert "$max_words" not in rendered and "$paraphrase" not in rendered and "$tone" not in rendered
    with pytest.raises(PromptError):
        render_prompt("clue_writer")  # missing required variables


def test_prompt_loader_rejects_missing_or_invalid_names():
    with pytest.raises(PromptError):
        load_prompt("does_not_exist")
    with pytest.raises(PromptError):
        load_prompt("../secrets")
    # Extra variables are harmless for string.Template.
    assert render_prompt("smoke", unexpected="x") == load_prompt("smoke")


def test_creator_modules_load_prompts_from_the_prompts_folder(sample_snapshot):
    assert candidate_miner._SYSTEM_PROMPT == load_prompt("candidate_miner")
    assert quality_judge._JUDGE_SYSTEM_PROMPT == load_prompt("clue_judge")

    article = next(a for a in sample_snapshot.articles if "trailer" in a.title.lower())
    messages = build_clue_messages(
        answer="TRAILER",
        planned_basis="headline",
        article=article,
        policy=default_v0_policy(),
    )
    system = messages[0]["content"]
    assert system.startswith(load_prompt("clue_writer").split("$max_words")[0].strip())
    assert "at most 16 words" in system
