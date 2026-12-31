"""Pydantic contracts used across NewsWeave.

Hard format validity of puzzle files is decided by the official `check_puzzle.py`
(mirrored in `newsweave.validation.rules`). The models here describe the *intended*
shape for data NewsWeave produces and stores, so generated artifacts are schema-clean
by construction.
"""

from __future__ import annotations

from datetime import date as Date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Topic = Literal["sports", "entertainment", "current_affairs", "other"]
Direction = Literal["across", "down"]
Persona = Literal["sports_fan", "entertainment_fan", "current_affairs_fan"]

GRID_SIZE = 9
WORD_COUNT = 8
TARGET_BAND = (5, 6)
TOPIC_ORDER: tuple[str, ...] = ("sports", "entertainment", "current_affairs", "other")
PERSONA_LIMITS: dict[str, int] = {
    "sports_fan": 3,
    "entertainment_fan": 4,
    "current_affairs_fan": 6,
}
PERSONA_SPECIALTY: dict[str, str] = {
    "sports_fan": "sports",
    "entertainment_fan": "entertainment",
    "current_affairs_fan": "current_affairs",
}


def _validate_canonical_date(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")  # noqa: TRY004
    try:
        parsed = Date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}; expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"date {value!r} must be canonical YYYY-MM-DD")
    return value


# ---------------------------------------------------------------------------
# Puzzle / play contracts (final submission shape)
# ---------------------------------------------------------------------------


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")
    published_date: str

    @field_validator("published_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return _validate_canonical_date(value)

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source title must not be blank")
        return value


class PuzzleWord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[1-9][0-9]*[AD]$")
    direction: Direction
    row: int = Field(ge=1, le=GRID_SIZE)
    col: int = Field(ge=1, le=GRID_SIZE)
    answer: str = Field(pattern=r"^[A-Z]{3,9}$")
    clue: str = Field(min_length=1)
    topic: Topic
    source: Source

    @field_validator("clue")
    @classmethod
    def _clue_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("clue must not be blank")
        return value


class PlayAttempt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1)
    guess: str = ""

    @field_validator("guess")
    @classmethod
    def _guess_format(cls, value: str) -> str:
        if not isinstance(value, str) or not all("A" <= ch <= "Z" for ch in value):
            raise ValueError("guess must be empty or uppercase A-Z only")
        return value


class PlayLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    persona: Persona
    attempts: list[PlayAttempt]
    gave_up: bool
    words_solved: int = Field(ge=0, le=WORD_COUNT)


class PuzzleCore(BaseModel):
    """A puzzle before plays are attached (creator-side artifact)."""

    model_config = ConfigDict(extra="forbid")

    puzzle_id: str = Field(min_length=1)
    news_date: str
    grid: list[str]
    words: list[PuzzleWord]

    @field_validator("news_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return _validate_canonical_date(value)

    @field_validator("grid")
    @classmethod
    def _grid_shape(cls, value: list[str]) -> list[str]:
        if len(value) != GRID_SIZE:
            raise ValueError(f"grid must contain exactly {GRID_SIZE} rows")
        for index, row in enumerate(value):
            if len(row) != GRID_SIZE or any(not ("A" <= ch <= "Z" or ch == "#") for ch in row):
                raise ValueError(f"grid row {index + 1} must be {GRID_SIZE} chars of A-Z or #")
        return value

    @field_validator("words")
    @classmethod
    def _word_count(cls, value: list[PuzzleWord]) -> list[PuzzleWord]:
        if len(value) != WORD_COUNT:
            raise ValueError(f"puzzle must contain exactly {WORD_COUNT} words")
        return value

    @model_validator(mode="after")
    def _unique_and_consistent(self) -> PuzzleCore:
        ids = [w.id for w in self.words]
        if len(set(ids)) != len(ids):
            raise ValueError("word ids must be unique")
        answers = [w.answer for w in self.words]
        if len(set(answers)) != len(answers):
            raise ValueError("answers must be unique")
        for word in self.words:
            if word.source.published_date != self.news_date:
                raise ValueError(
                    f"{word.id}: source.published_date ({word.source.published_date}) "
                    f"must equal news_date ({self.news_date})"
                )
        return self


class Puzzle(PuzzleCore):
    """A complete puzzle file in the final submission shape."""

    plays: list[PlayLog]

    @field_validator("plays")
    @classmethod
    def _plays_are_complete(cls, value: list[PlayLog]) -> list[PlayLog]:
        if len(value) != 3:
            raise ValueError("puzzle must contain exactly one play per persona")
        personas = [p.persona for p in value]
        if sorted(personas) != sorted(PERSONA_LIMITS):
            raise ValueError("plays must contain exactly one play per persona")
        return value


# ---------------------------------------------------------------------------
# News snapshot contracts
# ---------------------------------------------------------------------------


class Article(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")
    published_at: str = Field(min_length=1)
    published_date: str
    section_id: str = Field(min_length=1)
    topic: Topic
    body_text: str
    word_count: int = Field(ge=0)
    body_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("published_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return _validate_canonical_date(value)


class NewsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    news_date: str
    source: str = "guardian"
    timezone: str = "UTC"
    fetched_at: str
    topic_mapping_version: int = 1
    articles: list[Article]
    counts: dict[str, int]

    @field_validator("news_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return _validate_canonical_date(value)

    @model_validator(mode="after")
    def _counts_and_dates(self) -> NewsSnapshot:
        actual = {topic: 0 for topic in TOPIC_ORDER}
        for article in self.articles:
            if article.published_date != self.news_date:
                raise ValueError(
                    f"article {article.article_id} published_date ({article.published_date}) "
                    f"does not match snapshot news_date ({self.news_date})"
                )
            actual[article.topic] += 1
        if self.counts != actual:
            raise ValueError(f"snapshot counts {self.counts} do not match actual {actual}")
        ids = [a.article_id for a in self.articles]
        if len(set(ids)) != len(ids):
            raise ValueError("article ids must be unique within a snapshot")
        return self


class RawFileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bytes: int = Field(ge=0)


class SnapshotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    news_date: str
    source: str
    fetched_at: str
    timezone: str
    topic_mapping_version: int
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    counts: dict[str, int]
    article_count: int = Field(ge=0)
    raw_files: list[RawFileEntry] = Field(default_factory=list)

    @field_validator("news_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return _validate_canonical_date(value)


# ---------------------------------------------------------------------------
# Creator state, self-improvement and run manifests
# ---------------------------------------------------------------------------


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
