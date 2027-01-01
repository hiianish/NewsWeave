from __future__ import annotations

import pytest

from newsweave.evaluation.metrics import (
    compute_round_metrics,
    persona_excess,
    persona_in_band,
    puzzle_reward,
)
from newsweave.player.simulator import TurnTrace
from newsweave.schemas import PlayLog


def play(persona: str, solved: int) -> PlayLog:
    return PlayLog(persona=persona, attempts=[], gave_up=False, words_solved=solved)


def trace(word: str, *, correct: bool, revealed: int) -> TurnTrace:
    return TurnTrace(
        word=word,
        guess="",
        confidence=50,
        pattern_seen="_" * 5,
        revealed_letters=revealed,
        correct=correct,
        streak_after=0,
        view_hash="x",
    )


@pytest.mark.parametrize(
    ("solved", "in_band", "excess"),
    [(0, False, 5), (4, False, 1), (5, True, 0), (6, True, 0), (7, False, 1), (8, False, 2)],
)
def test_persona_band_and_excess(solved, in_band, excess):
    assert persona_in_band(solved) is in_band
    assert persona_excess(solved) == excess


def test_reward_examples():
    assert puzzle_reward(3, 0) == 3
    assert puzzle_reward(0, 4) == -4
    assert puzzle_reward(0, 6) == -6
    assert puzzle_reward(1, 2) == -1


@pytest.mark.parametrize(
    ("sports", "ent", "ca", "band_hits", "band_excess", "reward"),
    [
        (5, 6, 5, 3, 0, 3),
        (7, 8, 7, 0, 4, -4),  # the live v0 draft: too easy everywhere
        (4, 5, 7, 1, 2, -1),
        (8, 8, 8, 0, 6, -6),
        (3, 4, 2, 0, 2 + 1 + 3, -6),
    ],
)
def test_compute_round_metrics_reward(sports, ent, ca, band_hits, band_excess, reward):
    plays = [
        play("sports_fan", sports),
        play("entertainment_fan", ent),
        play("current_affairs_fan", ca),
    ]
    metrics = compute_round_metrics(plays)
    assert metrics.solved == {"sports_fan": sports, "entertainment_fan": ent, "current_affairs_fan": ca}
    assert metrics.band_hits == band_hits
    assert metrics.band_excess == band_excess
    assert metrics.reward == reward
    assert metrics.in_band["sports_fan"] is (5 <= sports <= 6)


def test_unsupported_and_reveal_assisted_classification():
    plays = [
        play("sports_fan", 3),
        play("entertainment_fan", 0),
        play("current_affairs_fan", 0),
    ]
    internal_words = [
        {"id": "1A", "topic": "entertainment", "planned_basis": "body"},
        {"id": "2A", "topic": "current_affairs", "planned_basis": "body"},
        {"id": "3A", "topic": "sports", "planned_basis": "body"},
        {"id": "4A", "topic": "sports", "planned_basis": "headline"},
    ]
    traces = {
        "sports_fan": [
            trace("1A", correct=True, revealed=1),  # reveal-assisted body solve outside specialty
            trace("2A", correct=True, revealed=0),  # unsupported: body, no access, no reveals
            trace("3A", correct=True, revealed=0),  # own-specialty body solve (supported)
            trace("4A", correct=False, revealed=0),  # miss ignored
        ],
        "entertainment_fan": [],
        "current_affairs_fan": [],
    }
    metrics = compute_round_metrics(plays, traces=traces, internal_words=internal_words)
    assert metrics.reveal_assisted_solves == 1
    assert metrics.unsupported_solves == 1
