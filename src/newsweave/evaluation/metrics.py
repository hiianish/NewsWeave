"""Difficulty-band metrics and the creator reward.

Reward definition (per puzzle):
    band_hits   = number of personas solving 5 or 6 of 8
    band_excess = sum over personas of distance outside the [5, 6] band
    reward      = band_hits - band_excess
Perfect = +3 (all three personas in band); every persona outside the band lowers the reward,
whether too hard (below 5) or too easy (above 6).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from ..player.personas import PERSONA_ORDER
from ..schemas import PERSONA_SPECIALTY, PlayLog, RoundMetrics

TARGET_LOW = 5
TARGET_HIGH = 6
MAX_BAND_HITS = 3


def persona_in_band(solved: int) -> bool:
    return TARGET_LOW <= solved <= TARGET_HIGH


def persona_excess(solved: int) -> int:
    """Distance outside the target band: 0 in band, positive = too hard / too easy."""
    return max(0, TARGET_LOW - solved) + max(0, solved - TARGET_HIGH)


def puzzle_reward(band_hits: int, band_excess: int) -> int:
    return band_hits - band_excess


def _field(word: Any, name: str, default: Any = None) -> Any:
    if isinstance(word, dict):
        return word.get(name, default)
    return getattr(word, name, default)


def compute_round_metrics(
    plays: Sequence[PlayLog],
    *,
    traces: dict[str, list[Any]] | None = None,
    internal_words: Sequence[Any] | None = None,
) -> RoundMetrics:
    """Compute per-persona band metrics, reward and solve diagnostics.

    ``internal_words`` (with ``id``, ``topic`` and ``planned_basis``) plus per-turn traces let
    us classify correct solves as reveal-assisted (at least one letter had been revealed at
    attempt time) or unsupported (body-basis clue solved by a persona without body access and
    with zero revealed letters).
    """
    solved = {persona: 0 for persona in PERSONA_ORDER}
    for play in plays:
        if play.persona in solved:
            solved[play.persona] = play.words_solved
    in_band = {persona: persona_in_band(solved[persona]) for persona in PERSONA_ORDER}
    band_hits = sum(1 for value in in_band.values() if value)
    band_excess = sum(persona_excess(solved[persona]) for persona in PERSONA_ORDER)

    unsupported = 0
    reveal_assisted = 0
    if traces and internal_words is not None:
        words = {str(_field(w, "id")): w for w in internal_words}
        for persona in PERSONA_ORDER:
            for trace in traces.get(persona, []):
                if not trace.correct:
                    continue
                if trace.revealed_letters > 0:
                    reveal_assisted += 1
                    continue
                word = words.get(trace.word)
                if word is None:
                    continue
                basis = _field(word, "planned_basis", _field(word, "basis"))
                topic = _field(word, "topic")
                if basis == "body" and topic != PERSONA_SPECIALTY.get(persona):
                    unsupported += 1

    return RoundMetrics(
        solved=solved,
        in_band=in_band,
        band_hits=band_hits,
        band_excess=band_excess,
        reward=puzzle_reward(band_hits, band_excess),
        unsupported_solves=unsupported,
        reveal_assisted_solves=reveal_assisted,
    )


def solved_from_plays(plays: Iterable[PlayLog]) -> dict[str, int]:
    return {persona: 0 for persona in PERSONA_ORDER} | {p.persona: p.words_solved for p in plays}
