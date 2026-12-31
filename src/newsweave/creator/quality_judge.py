"""Independent LLM judge for clue quality, accuracy and reading-access basis."""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config import ModelSettings
from ..llm import LLMClient
from ..prompts import load_prompt
from ..schemas import Article
from .models import JudgeScores


class ClueJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accuracy: int = Field(ge=0, le=2)
    fairness: int = Field(ge=0, le=2)
    nontriviality: int = Field(ge=0, le=2)
    clarity_interest: int = Field(ge=0, le=2)
    basis_judged: Literal["headline", "body"]
    reason: str = Field(min_length=1)


_JUDGE_SYSTEM_PROMPT = load_prompt("clue_judge")


def build_judge_messages(
    *,
    clue: str,
    answer: str,
    planned_basis: str,
    article: Article,
) -> list[dict[str, str]]:
    payload = {
        "clue": clue,
        "answer": answer,
        "claimed_basis": planned_basis,
        "topic": article.topic,
        "source_headline": article.title,
        "source_article_body": article.body_text,
    }
    user = (
        "<judge_input>\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n"
        "</judge_input>\n"
        "Score this clue now."
    )
    return [{"role": "system", "content": _JUDGE_SYSTEM_PROMPT}, {"role": "user", "content": user}]


def rejection_reasons(judgement: ClueJudgement, planned_basis: str) -> list[str]:
    """Empty list means accepted."""
    reasons: list[str] = []
    if judgement.accuracy != 2:
        reasons.append(f"accuracy scored {judgement.accuracy}/2 (must be 2)")
    if judgement.fairness < 1:
        reasons.append(f"fairness scored {judgement.fairness}/2 (must be at least 1)")
    if judgement.nontriviality < 1:
        reasons.append(f"nontriviality scored {judgement.nontriviality}/2 (must be at least 1)")
    if judgement.clarity_interest < 1:
        reasons.append(f"clarity_interest scored {judgement.clarity_interest}/2 (must be at least 1)")
    if judgement.basis_judged != planned_basis:
        reasons.append(
            f"clue is actually '{judgement.basis_judged}' basis, not '{planned_basis}'; "
            "rewrite it to match the planned basis"
        )
    if reasons:
        reasons.append(f"judge reason: {judgement.reason}")
    return reasons


def judge_clue(
    client: LLMClient,
    role: ModelSettings,
    *,
    clue: str,
    answer: str,
    planned_basis: str,
    article: Article,
    session_id: str,
) -> ClueJudgement:
    result = client.complete_json(
        model=role.model,
        messages=build_judge_messages(
            clue=clue, answer=answer, planned_basis=planned_basis, article=article
        ),
        schema=ClueJudgement,
        session_id=session_id,
        effort=role.effort,
        temperature=role.temperature,
        seed=role.seed,
        max_tokens=role.max_tokens,
    )
    return result.parsed


def to_judge_scores(judgement: ClueJudgement) -> JudgeScores:
    return JudgeScores(
        accuracy=judgement.accuracy,
        fairness=judgement.fairness,
        nontriviality=judgement.nontriviality,
        clarity_interest=judgement.clarity_interest,
        basis_judged=judgement.basis_judged,
        reason=judgement.reason,
    )
