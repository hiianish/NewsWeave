"""Grounded clue writing for one answer from one source article."""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ..config import ModelSettings
from ..llm import LLMClient
from ..prompts import render_prompt
from ..schemas import Article, Policy
from .text import clue_contains_answer, evidence_in_article, normalize_ws


class ClueDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clue: str
    basis: Literal["headline", "body"]
    evidence_quote: str
    answer_in_headline: bool = False


def build_clue_messages(
    *,
    answer: str,
    planned_basis: str,
    article: Article,
    policy: Policy,
    guidance: str = "",
    lessons: list[str] | None = None,
) -> list[dict[str, str]]:
    style: dict[str, Any] = dict(policy.clue_style or {})
    max_words = int(style.get("max_words", 16) or 16)
    system = render_prompt("clue_writer", max_words=max_words)
    if guidance.strip():
        system += f"\n\nEditor guidance:\n{guidance.strip()}"
    if lessons:
        system += "\n\nLessons from previous rounds:\n" + "\n".join(f"- {l}" for l in lessons if l.strip())

    payload = {
        "answer": answer,
        "length": len(answer),
        "topic": article.topic,
        "planned_basis": planned_basis,
        "source_headline": article.title,
        "source_article_body": article.body_text,
        "style": style,
    }
    user = (
        "<target>\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n"
        "</target>\n"
        "Write the clue now."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def validate_clue_draft(
    draft: ClueDraft,
    *,
    answer: str,
    planned_basis: str,
    article: Article,
    policy: Policy,
) -> list[str]:
    """Deterministic checks applied before the LLM judge sees a clue."""
    errors: list[str] = []
    clue = normalize_ws(draft.clue)
    if not clue:
        errors.append("clue is empty")
        return errors

    style = policy.clue_style or {}
    try:
        max_words = int(style.get("max_words", 16) or 16)
    except (TypeError, ValueError):
        max_words = 16
    word_count = len(clue.split())
    if word_count > max_words:
        errors.append(f"clue has {word_count} words; maximum is {max_words}")

    if clue_contains_answer(clue, answer):
        errors.append(
            "clue contains the answer letters as a substring after normalisation; rewrite to avoid the answer"
        )

    if draft.basis != planned_basis:
        errors.append(f"basis must be {planned_basis!r} for this word (got {draft.basis!r})")

    if article.topic == "other" and planned_basis != "headline":
        errors.append("topic 'other' clues must be headline-basis")

    evidence = normalize_ws(draft.evidence_quote)
    if not evidence:
        errors.append("evidence_quote is required")
    elif not evidence_in_article(evidence, article.title, article.body_text):
        errors.append("evidence_quote is not a verbatim substring of the source article")

    return errors


def request_clue(
    client: LLMClient,
    role: ModelSettings,
    *,
    messages: list[dict[str, str]],
    session_id: str,
) -> ClueDraft:
    result = client.complete_json(
        model=role.model,
        messages=messages,
        schema=ClueDraft,
        session_id=session_id,
        effort=role.effort,
        temperature=role.temperature,
        seed=role.seed,
        max_tokens=role.max_tokens,
    )
    return result.parsed
