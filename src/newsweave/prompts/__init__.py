"""Central prompt templates for NewsWeave.

Every LLM prompt lives as a Markdown file in this folder so wording can be reviewed and
edited in one place. Files use ``string.Template`` placeholders (``$name``); literal dollar
signs must be escaped as ``$$``. JSON braces in prompt text need no escaping.
"""

from __future__ import annotations

import re
from importlib import resources
from string import Template
from typing import Any

PROMPT_NAMES: tuple[str, ...] = (
    "candidate_miner",
    "clue_writer",
    "clue_judge",
    "meta_improver",
    "player",
    "smoke",
)
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")


class PromptError(ValueError):
    """Raised when a prompt template is missing, empty or rendered with missing variables."""


def load_prompt(name: str) -> str:
    """Return the raw (trimmed) template text for a prompt name."""
    if not _NAME_RE.fullmatch(name):
        raise PromptError(f"invalid prompt name: {name!r}")
    try:
        raw = resources.files(__package__).joinpath(f"{name}.md").read_text(encoding="utf-8")
    except (FileNotFoundError, ModuleNotFoundError) as exc:
        raise PromptError(f"prompt template not found: {name}.md") from exc
    text = raw.strip()
    if not text:
        raise PromptError(f"prompt template is empty: {name}.md")
    return text


def render_prompt(name: str, **variables: Any) -> str:
    """Load a prompt template and substitute ``$variable`` placeholders."""
    template = Template(load_prompt(name))
    try:
        return template.substitute({key: str(value) for key, value in variables.items()})
    except KeyError as exc:
        raise PromptError(f"missing variable {exc.args[0]!r} for prompt {name!r}") from exc
    except ValueError as exc:
        raise PromptError(f"invalid template syntax in prompt {name!r}: {exc}") from exc
