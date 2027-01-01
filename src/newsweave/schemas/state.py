"""Creator state, self-improvement and run manifest contracts."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import TARGET_BAND, Topic


def default_selection_weights() -> dict[str, float]:
    return {
        "salience": 0.35,
        "clueability": 0.25,
        "source_diversity": 0.15,
        "proper_noun_preference": 0.10,
        "literal_headline_penalty": 0.15,
    }


def default_clue_style() -> dict[str, Any]:
    return {"max_words": 16, "paraphrase": "medium", "tone": "newsy-plain", "gimmicks": False}


def default_retry_budget() -> dict[str, int]:
    return {"clue_rewrites": 3, "layout_restarts": 20}


class PersonaConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Topic
    miss_limit: int = Field(ge=1)


class ImmutableBlock(BaseModel):
    """Parts of the creator state that the meta-improver is never allowed to change."""

    model_config = ConfigDict(extra="forbid")

    target_band: tuple[int, int] = TARGET_BAND
    personas: dict[str, PersonaConfig]
    player_manifest_hash: str
    validator_sha256: str
    date_plan_hash: str


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic_target: dict[str, int]
    body_basis_target: dict[str, int]
    selection_weights: dict[str, float] = Field(default_factory=default_selection_weights)
    clue_style: dict[str, Any] = Field(default_factory=default_clue_style)
    retry_budget: dict[str, int] = Field(default_factory=default_retry_budget)


class CreatorState(BaseModel):
    """Versioned creator state (`v0..v5`).

    The meta-improver may only edit policy/guidance/lessons via bounded patches
    (`newsweave.state.patch`). Hashes are computed by `newsweave.state`.
    """

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    version: int = Field(ge=0)
    label: str = Field(min_length=1)
    parent_hash: str | None = None
    immutable: ImmutableBlock
    policy: Policy
    guidance: dict[str, str] = Field(
        default_factory=lambda: {"candidate_miner": "", "selector": "", "clue_writer": ""}
    )
    lessons: list[str] = Field(default_factory=list)
    hash: str | None = None


class StateRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    hash: str


class PatchChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op: Literal["replace", "append", "remove"]
    path: str
    value: Any = None


class MetaPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnosis: str
    hypothesis: str = ""
    changes: list[PatchChange] = Field(default_factory=list)
    expected_effect: dict[str, str] = Field(default_factory=dict)


class RoundMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    solved: dict[str, int]
    in_band: dict[str, bool]
    band_hits: int = Field(ge=0, le=3)
    band_excess: int = Field(ge=0)
    reward: int = 0  # band_hits - band_excess; 3 is perfect, higher is better
    unsupported_solves: int = Field(default=0, ge=0)
    reveal_assisted_solves: int = Field(default=0, ge=0)


class OutcomeCell(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str
    topic: Topic
    basis: Literal["headline", "body"]
    access: dict[str, bool]
    results: dict[str, str]


class RoundMetaSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    diagnosis: str
    hypothesis: str = ""
    changes: list[PatchChange] = Field(default_factory=list)
    expected_effect: dict[str, str] = Field(default_factory=dict)
    applied: bool = True
    fallback_noop: bool = False
    attempts: int = 1


class RoundRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    round: int = Field(ge=1)
    news_date: str
    puzzle_id: str
    state_before: StateRef
    state_after: StateRef
    player_manifest_hash: str
    metrics: RoundMetrics
    outcome_matrix: list[OutcomeCell] = Field(default_factory=list)
    meta: RoundMetaSummary


class RunManifest(BaseModel):
    """Run-level manifest; extra fields are allowed so later stages can add detail."""

    model_config = ConfigDict(extra="allow")

    schema_version: int = 1
    run_id: str
    created_at: str
    updated_at: str | None = None
    config_hash: str | None = None
    date_plan_hash: str | None = None
    player_manifest_hash: str | None = None
    state_hashes: dict[str, str] = Field(default_factory=dict)
    models: dict[str, Any] = Field(default_factory=dict)
    prompt_hashes: dict[str, str] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    artifacts: dict[str, str] = Field(default_factory=dict)
    checker_passed: bool | None = None
