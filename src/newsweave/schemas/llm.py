"""Structured-output schemas for every LLM call (validated with Pydantic).

These are the exact shapes requested via ``response_format: json_schema`` by
``LLMClient.complete_json`` and re-validated locally before use. Every model forbids extra
fields so a drifting model response triggers a repair retry instead of being silently used.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CandidateProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    article_id: str
    evidence_quote: str
    suggested_basis: Literal["headline", "body"]
    proper_noun: bool
    salience: int = Field(ge=1, le=5)
    clueability: int = Field(ge=1, le=5)


class CandidateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[CandidateProposal]


class ClueDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clue: str
    basis: Literal["headline", "body"]
    evidence_quote: str
    answer_in_headline: bool = False


class ClueJudgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    accuracy: int = Field(ge=0, le=2)
    fairness: int = Field(ge=0, le=2)
    nontriviality: int = Field(ge=0, le=2)
    clarity_interest: int = Field(ge=0, le=2)
    basis_judged: Literal["headline", "body"]
    reason: str = Field(min_length=1)


class SmokeReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    note: str
