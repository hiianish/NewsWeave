"""Shared type aliases, constants and validators for NewsWeave schemas."""

from __future__ import annotations

from datetime import date as Date
from typing import Literal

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


def validate_canonical_date(value: str) -> str:
    """Validate a canonical YYYY-MM-DD string and return it unchanged."""
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")  # noqa: TRY004
    try:
        parsed = Date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"invalid date {value!r}; expected YYYY-MM-DD") from exc
    if parsed.isoformat() != value:
        raise ValueError(f"date {value!r} must be canonical YYYY-MM-DD")
    return value
