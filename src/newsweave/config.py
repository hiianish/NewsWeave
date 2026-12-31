"""Runtime configuration for NewsWeave.

Loads `configs/release.yaml`, validates the runtime date plan, model settings and budgets,
and exposes truthful model capability constraints for the OpenCode Go models we recommend.

API keys are *never* stored in YAML: they are read from environment variables
(see `.env.example`).
"""

from __future__ import annotations

import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

TOPICS: tuple[str, ...] = ("sports", "entertainment", "current_affairs", "other")
PERSONAS: tuple[str, ...] = ("sports_fan", "entertainment_fan", "current_affairs_fan")
ROLE_NAMES: tuple[str, ...] = ("creator", "judge", "meta", "player")

# Capability table for recommended OpenCode Go models, taken from the Go model catalogue.
# Unknown models are allowed (with no extra checks) so the config can be re-pointed later.
MODEL_CAPABILITIES: dict[str, dict[str, Any]] = {
    "deepseek-v4.1-flash": {"efforts": {"low", "high", "max"}, "temperature": True},
    "deepseek-v4-pro": {"efforts": {"high", "max"}, "temperature": True},
    "claude-haiku-5-5": {"efforts": {"low", "medium", "high", "xhigh", "max"}, "temperature": False},
    "glm-5.3-flash": {"efforts": {"low", "high", "max"}, "temperature": True},
    "gpt-6-luna": {"efforts": {"none", "low", "medium", "high", "xhigh", "max"}, "temperature": True},
}


class ConfigError(ValueError):
    """Raised when the runtime configuration is missing or invalid."""


def parse_iso_date(value: str) -> date:
    """Parse a canonical YYYY-MM-DD date string."""
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")  # noqa: TRY004
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}; expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"date {value!r} must be canonical YYYY-MM-DD")
    return parsed


class NewsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: Literal["guardian"] = "guardian"
    timezone: str = "UTC"
    min_articles_per_topic: dict[str, int]
    max_articles_per_topic: int = Field(default=12, ge=1, le=50)
    min_body_words: int = Field(default=80, ge=1)
    body_char_limit: int = Field(default=8000, ge=200)
    guardian_page_size: int = Field(default=20, ge=1, le=50)

    @field_validator("timezone")
    @classmethod
    def _valid_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"unknown timezone {value!r}") from exc
        return value

    @field_validator("min_articles_per_topic")
    @classmethod
    def _valid_minimums(cls, value: dict[str, int]) -> dict[str, int]:
        if set(value) != set(TOPICS):
            raise ValueError(f"min_articles_per_topic must list exactly {', '.join(TOPICS)}")
        for topic, minimum in value.items():
            if minimum < 0:
                raise ValueError(f"min_articles_per_topic[{topic}] must be >= 0")
        return value

    @model_validator(mode="after")
    def _max_covers_min(self) -> NewsConfig:
        for topic, minimum in self.min_articles_per_topic.items():
            if self.max_articles_per_topic < minimum:
                raise ValueError(
                    f"max_articles_per_topic ({self.max_articles_per_topic}) must be >= "
                    f"min_articles_per_topic[{topic}] ({minimum})"
                )
        return self


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: str = Field(min_length=1)
    effort: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    seed: int | None = None
    max_tokens: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _check_model_capabilities(self) -> ModelSettings:
        caps = MODEL_CAPABILITIES.get(self.model)
        if caps is None:
            return self
        if self.temperature is not None and not caps["temperature"]:
            raise ValueError(
                f"model {self.model!r} does not accept a temperature parameter; "
                "remove `temperature` from this role's config"
            )
        if self.effort is not None and self.effort not in caps["efforts"]:
            allowed = ", ".join(sorted(caps["efforts"]))
            raise ValueError(f"model {self.model!r} effort must be one of: {allowed}")
        return self


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["opencode-go"] = "opencode-go"
    base_url: str = Field(default="https://opencode.ai/inference/go/openai/v1")
    creator: ModelSettings
    judge: ModelSettings
    meta: ModelSettings
    player: ModelSettings

    @field_validator("base_url")
    @classmethod
    def _valid_base_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("base_url must start with http:// or https://")
        return value.rstrip("/")

    def role(self, name: str) -> ModelSettings:
        if name not in ROLE_NAMES:
            raise KeyError(f"unknown role {name!r}")
        return getattr(self, name)

    def distinct_models(self) -> list[str]:
        seen: list[str] = []
        for name in ROLE_NAMES:
            model = getattr(self, name).model
            if model not in seen:
                seen.append(model)
        return seen


class DatesConfig(BaseModel):
    """Runtime news-date plan.

    All dates are *news publication dates*, not execution dates. Rounds and the final run
    can execute back-to-back on the same calendar day.
    """

    model_config = ConfigDict(extra="forbid")

    release_date: date
    loop: list[date]
    final: list[date]

    @model_validator(mode="after")
    def _validate_plan(self) -> DatesConfig:
        if len(self.loop) != 5:
            raise ValueError("loop must contain exactly 5 dates")
        if len(self.final) != 3:
            raise ValueError("final must contain exactly 3 dates")
        if any(self.loop[i] >= self.loop[i + 1] for i in range(len(self.loop) - 1)):
            raise ValueError("loop dates must be strictly ascending and unique")
        if any(self.final[i] >= self.final[i + 1] for i in range(len(self.final) - 1)):
            raise ValueError("final dates must be strictly ascending and unique")
        if set(self.loop) & set(self.final):
            overlap = sorted(d.isoformat() for d in set(self.loop) & set(self.final))
            raise ValueError(f"loop and final dates must be disjoint; overlap: {', '.join(overlap)}")
        expected_last_final = self.release_date - timedelta(days=1)
        if self.final[-1] != expected_last_final:
            raise ValueError(
                f"last final date ({self.final[-1]}) must equal release_date - 1 day "
                f"({expected_last_final})"
            )
        if self.loop[-1] >= self.final[0]:
            raise ValueError("all loop dates must be earlier than every final date")
        return self

    def all_dates(self) -> list[date]:
        return [*self.loop, *self.final]

    def date_plan_hash(self) -> str:
        """Stable hash of the date plan (used in the creator state's immutable block)."""
        payload = {
            "release_date": self.release_date.isoformat(),
            "loop": [d.isoformat() for d in self.loop],
            "final": [d.isoformat() for d in self.final],
        }
        import hashlib

        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


class BudgetsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_list_price_usd: float = Field(default=20.0, gt=0.0)
    max_calls_per_day: int = Field(default=40, ge=1)


class ReleaseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(min_length=1)
    news: NewsConfig
    dates: DatesConfig
    llm: LLMConfig
    budgets: BudgetsConfig

    def to_canonical_json(self) -> str:
        return json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))


def load_config(path: str | Path = "configs/release.yaml") -> ReleaseConfig:
    """Load and validate a release configuration file."""
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigError(f"config file not found: {config_path}")
    try:
        raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"could not parse YAML in {config_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"config file {config_path} must contain a YAML mapping")
    try:
        return ReleaseConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"invalid config {config_path}:\n{exc}") from exc


def env_key_status() -> dict[str, bool]:
    """Report whether required API keys are present without exposing their values."""
    return {
        "GUARDIAN_API_KEY": bool(os.environ.get("GUARDIAN_API_KEY", "").strip()),
        "OPENCODE_API_KEY": bool(os.environ.get("OPENCODE_API_KEY", "").strip()),
    }


def require_env_key(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(
            f"environment variable {name} is not set. Add it to your .env file "
            "(see .env.example) and try again."
        )
    return value
