"""Frozen-player manifest contracts.

The manifest hash-commits everything that defines the player: persona table, model settings,
attempt/reveal policy, prompt template and the code files that implement the player.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .common import Topic


class PlayerChoice(BaseModel):
    """One sequential turn of the frozen player: pick ONE remaining word and a guess."""

    model_config = ConfigDict(extra="forbid")

    word: str = Field(min_length=1)
    guess: str = ""
    confidence: int = Field(ge=0, le=100)

    @field_validator("guess")
    @classmethod
    def _guess_format(cls, value: str) -> str:
        if not isinstance(value, str) or not all("A" <= ch <= "Z" for ch in value):
            raise ValueError("guess must be empty or uppercase A-Z only")
        return value


class PlayerPersonaSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Topic
    miss_limit: int = Field(ge=1)


class PlayerModelSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = "opencode-go"
    model: str = Field(min_length=1)
    effort: str | None = None
    temperature: float | None = None
    seed: int | None = None
    max_tokens: int | None = None


class PlayerManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    attempt_policy: str
    reveal_rule: str
    personas: dict[str, PlayerPersonaSpec]
    model: PlayerModelSpec
    code_hashes: dict[str, str]
    prompt_hashes: dict[str, str]
    manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
