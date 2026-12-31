"""Data structures used inside the creator pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..schemas import PuzzleCore


class CreatorError(RuntimeError):
    """Base class for creator pipeline failures."""


class CandidateMiningError(CreatorError):
    """Raised when no usable candidate pool can be built from the snapshot."""


class SelectionError(CreatorError):
    """Raised when word selection cannot satisfy the plan."""


class LayoutError(CreatorError):
    """Raised when no valid layout can be built."""


class ClueGenerationError(CreatorError):
    """Raised when a grounded, judge-accepted clue cannot be produced."""


@dataclass(frozen=True)
class Candidate:
    """A verified answer candidate from a snapshot article."""

    answer: str
    article_id: str
    topic: str
    source_title: str
    source_url: str
    published_date: str
    evidence_quote: str
    suggested_basis: str  # "headline" or "body"
    proper_noun: bool
    salience: int  # 1-5
    clueability: int  # 1-5
    in_headline: bool
    length: int


@dataclass(frozen=True)
class Slot:
    topic: str
    basis: str


@dataclass
class SelectedWord:
    candidate: Candidate
    slot_topic: str
    slot_basis: str
    planned_basis: str
    deviation: str | None = None


@dataclass
class SelectionResult:
    words: list[SelectedWord]
    deviations: list[str] = field(default_factory=list)
    slots_requested: list[Slot] = field(default_factory=list)


@dataclass(frozen=True)
class LayoutPlacement:
    id: str
    direction: str
    row: int  # 1-based
    col: int  # 1-based
    answer: str


@dataclass
class LayoutSolution:
    grid: list[str]
    placements: list[LayoutPlacement]

    def placement_by_answer(self) -> dict[str, LayoutPlacement]:
        return {p.answer: p for p in self.placements}


@dataclass
class JudgeScores:
    accuracy: int
    fairness: int
    nontriviality: int
    clarity_interest: int
    basis_judged: str
    reason: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "accuracy": self.accuracy,
            "fairness": self.fairness,
            "nontriviality": self.nontriviality,
            "clarity_interest": self.clarity_interest,
            "basis_judged": self.basis_judged,
            "reason": self.reason,
        }


@dataclass
class ClueResult:
    clue: str
    basis: str
    evidence_quote: str
    answer_in_headline_draft: bool
    clue_attempts: int
    judge: JudgeScores


@dataclass
class InternalWordRecord:
    id: str
    direction: str
    row: int
    col: int
    answer: str
    clue: str
    topic: str
    source_title: str
    source_url: str
    published_date: str
    article_id: str
    planned_basis: str
    evidence_quote: str
    in_headline: bool
    clue_attempts: int
    judge_scores: dict[str, Any]
    slot_topic: str
    slot_basis: str
    deviation: str | None = None

    def to_schema_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "direction": self.direction,
            "row": self.row,
            "col": self.col,
            "answer": self.answer,
            "clue": self.clue,
            "topic": self.topic,
            "source": {
                "title": self.source_title,
                "url": self.source_url,
                "published_date": self.published_date,
            },
        }


@dataclass
class PlanSummary:
    requested_topic: dict[str, int]
    requested_body_basis: dict[str, int]
    actual_topic: dict[str, int]
    actual_body_basis: dict[str, int]
    deviations: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "topic_target": self.requested_topic,
            "body_basis_target": self.requested_body_basis,
            "actual_topic": self.actual_topic,
            "actual_body_basis": self.actual_body_basis,
            "deviations": list(self.deviations),
        }


@dataclass
class GenerationResult:
    puzzle: PuzzleCore
    internal_words: list[InternalWordRecord]
    plan: PlanSummary
    attempts: int
    candidate_pool_size: int
    seed: int

    def internal_word_dicts(self) -> list[dict[str, Any]]:
        """Internal metadata (never serialised into final puzzle files)."""
        return [
            {
                "id": w.id,
                "direction": w.direction,
                "row": w.row,
                "col": w.col,
                "answer": w.answer,
                "clue": w.clue,
                "topic": w.topic,
                "source": {
                    "title": w.source_title,
                    "url": w.source_url,
                    "published_date": w.published_date,
                },
                "_internal": {
                    "article_id": w.article_id,
                    "basis": w.planned_basis,
                    "evidence_quote": w.evidence_quote,
                    "in_headline": w.in_headline,
                    "planned_basis": w.planned_basis,
                    "slot_topic": w.slot_topic,
                    "slot_basis": w.slot_basis,
                    "deviation": w.deviation,
                    "judge_scores": w.judge_scores,
                    "attempts_in_generation": w.clue_attempts,
                },
            }
            for w in self.internal_words
        ]
