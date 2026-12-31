"""Puzzle and play contracts (the final submission shape)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .common import (
    GRID_SIZE,
    PERSONA_LIMITS,
    WORD_COUNT,
    Direction,
    Persona,
    Topic,
    validate_canonical_date,
)


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")
    published_date: str

    @field_validator("published_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return validate_canonical_date(value)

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
        return validate_canonical_date(value)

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
