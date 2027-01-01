"""Frozen persona table for the NewsWeave player."""

from __future__ import annotations

from dataclasses import dataclass

from ..schemas.common import PERSONA_LIMITS, PERSONA_SPECIALTY


@dataclass(frozen=True)
class Persona:
    name: str
    specialty: str
    miss_limit: int
    reading_profile: str


PERSONA_ORDER: tuple[str, ...] = ("sports_fan", "entertainment_fan", "current_affairs_fan")

PERSONAS: dict[str, Persona] = {
    "sports_fan": Persona(
        name="sports_fan",
        specialty="sports",
        miss_limit=3,
        reading_profile=(
            "You are a sports fan. You read full articles about sports: cricket, football and other "
            "sports. For every other topic you only see the headline."
        ),
    ),
    "entertainment_fan": Persona(
        name="entertainment_fan",
        specialty="entertainment",
        miss_limit=4,
        reading_profile=(
            "You are an entertainment fan. You read full articles about films, music and "
            "celebrities. For every other topic you only see the headline."
        ),
    ),
    "current_affairs_fan": Persona(
        name="current_affairs_fan",
        specialty="current_affairs",
        miss_limit=6,
        reading_profile=(
            "You are a current affairs fan. You read full articles about politics, business and "
            "tech. For every other topic you only see the headline."
        ),
    ),
}

# The frozen table must agree with the checker/persona constants in the schemas package.
assert tuple(PERSONA_LIMITS[p.name] for p in PERSONAS.values()) == (
    PERSONAS["sports_fan"].miss_limit,
    PERSONAS["entertainment_fan"].miss_limit,
    PERSONAS["current_affairs_fan"].miss_limit,
)
assert PERSONA_SPECIALTY == {p.name: p.specialty for p in PERSONAS.values()}


def get_persona(name: str) -> Persona:
    if name not in PERSONAS:
        raise KeyError(f"unknown persona {name!r}; expected one of {', '.join(PERSONA_ORDER)}")
    return PERSONAS[name]


def ordered_personas() -> tuple[Persona, ...]:
    return tuple(PERSONAS[name] for name in PERSONA_ORDER)
