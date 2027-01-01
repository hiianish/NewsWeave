"""Frozen player solver: prompt construction and guarded LLM choice for one turn."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ..config import ModelSettings
from ..llm import LLMClient, make_session_id
from ..prompts import render_prompt
from ..schemas import PlayerChoice
from .personas import Persona

MAX_CHOICE_ATTEMPTS = 3


class PlayerChoiceError(RuntimeError):
    """Raised when the player model cannot produce a valid remaining-word choice."""


def build_player_messages(persona: Persona, view: dict[str, Any]) -> list[dict[str, str]]:
    system = render_prompt(
        "player",
        persona_name=persona.name,
        reading_profile=persona.reading_profile,
        miss_limit=persona.miss_limit,
    )
    user = (
        "<turn>\n"
        f"{json.dumps(view, ensure_ascii=False)}\n"
        "</turn>\n"
        "Choose your next attempt and return JSON."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def make_llm_chooser(
    client: LLMClient,
    role: ModelSettings,
    persona: Persona,
    *,
    session_id: str | None = None,
    max_choice_attempts: int = MAX_CHOICE_ATTEMPTS,
) -> Callable[[dict[str, Any]], PlayerChoice]:
    """Return a chooser(view) -> PlayerChoice backed by the frozen player model.

    A schema-valid response naming a word that is not in the remaining list is retried with a
    correction message, bounded by ``max_choice_attempts``. The model never receives explicit
    right/wrong verdicts or unrevealed letters.
    """
    sid = session_id or make_session_id(f"player-{persona.name}")

    def choose(view: dict[str, Any]) -> PlayerChoice:
        remaining_ids = {item["id"] for item in view.get("remaining", [])}
        if not remaining_ids:
            raise PlayerChoiceError("cannot choose from an empty remaining list")
        base_messages = build_player_messages(persona, view)
        messages = list(base_messages)
        last_error = ""
        for _attempt in range(max(1, int(max_choice_attempts))):
            result = client.complete_json(
                model=role.model,
                messages=messages,
                schema=PlayerChoice,
                session_id=sid,
                effort=role.effort,
                temperature=role.temperature,
                seed=role.seed,
                max_tokens=role.max_tokens,
            )
            choice = result.parsed
            if choice.word in remaining_ids:
                return choice
            last_error = (
                f"word {choice.word!r} is not in the remaining list; "
                f"choose one of {sorted(remaining_ids)}"
            )
            messages = [
                *base_messages,
                {
                    "role": "user",
                    "content": (
                        f"Your previous choice was invalid: {last_error}. "
                        "Return a valid JSON choice for a remaining word."
                    ),
                },
            ]
        raise PlayerChoiceError(
            f"{persona.name}: no valid remaining-word choice after {max_choice_attempts} attempts "
            f"({last_error})"
        )

    return choose
