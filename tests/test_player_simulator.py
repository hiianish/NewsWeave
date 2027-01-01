from __future__ import annotations

import json
from collections.abc import Callable

import pytest

from newsweave.player import (
    PlayerChoiceError,
    get_persona,
    play_persona,
)
from newsweave.schemas import PlayerChoice, Puzzle, PuzzleCore
from newsweave.validation.rules import check_puzzle_dict
from newsweave.validation.runner import run_official_checker


def core_from_sample(sample_data) -> PuzzleCore:
    return PuzzleCore.model_validate({k: v for k, v in sample_data.items() if k != "plays"})


def replay_chooser(sample_attempts: list[dict], observed: list[dict] | None = None) -> Callable:
    attempts = iter(sample_attempts)

    def choose(view: dict) -> PlayerChoice:
        if observed is not None:
            observed.append(view)
        remaining = {item["id"] for item in view["remaining"]}
        try:
            nxt = next(attempts)
        except StopIteration as exc:
            raise AssertionError("chooser called after scripted attempts were exhausted") from exc
        assert nxt["word"] in remaining
        return PlayerChoice(word=nxt["word"], guess=nxt["guess"], confidence=70)

    return choose


def test_engine_reproduces_sample_plays_and_passes_checker(sample_data, sample_snapshot, tmp_path):
    core = core_from_sample(sample_data)
    plays = []
    for sample_play in sample_data["plays"]:
        persona = get_persona(sample_play["persona"])
        outcome = play_persona(
            core, sample_snapshot, persona, replay_chooser(sample_play["attempts"])
        )
        assert outcome.play.model_dump(mode="json") == sample_play
        plays.append(outcome.play)

    full = Puzzle.model_validate({**core.model_dump(mode="json"), "plays": [p.model_dump(mode="json") for p in plays]})
    payload = full.model_dump(mode="json")
    assert check_puzzle_dict(payload) == []

    path = tmp_path / "played-sample.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    official = run_official_checker([path])
    assert official.passed, official.output
    assert "PASS" in official.output


def test_correct_solve_reveals_crossing_letters_on_next_turn(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")
    observed: list[dict] = []

    def choose(view: dict) -> PlayerChoice:
        observed.append(view)
        turn = len(observed)
        if turn == 1:
            assert all(item["pattern"] == "_" * len(item["pattern"]) for item in view["remaining"])
            return PlayerChoice(word="7A", guess="ACTOR", confidence=90)
        if turn == 2:
            by_id = {item["id"]: item for item in view["remaining"]}
            assert "7A" not in by_id
            assert by_id["6D"]["pattern"] == "__R___"
            return PlayerChoice(word="6D", guess="MERGER", confidence=80)
        # Then miss three times in a row to end the play.
        first = view["remaining"][0]["id"]
        return PlayerChoice(word=first, guess="", confidence=0)

    outcome = play_persona(core, sample_snapshot, sports, choose)
    assert len(observed) == 5
    assert outcome.play.attempts[0].word == "7A"
    assert outcome.play.attempts[1].word == "6D"
    assert [a.guess for a in outcome.play.attempts[2:]] == ["", "", ""]
    assert outcome.play.words_solved == 2
    assert outcome.play.gave_up is True
    assert [t.streak_after for t in outcome.traces] == [0, 0, 1, 2, 3]
    assert outcome.traces[0].pattern_seen == "_____" and outcome.traces[0].revealed_letters == 0
    assert outcome.traces[1].pattern_seen == "__R___" and outcome.traces[1].revealed_letters == 1
    assert outcome.traces[1].correct is True


def test_wrong_and_blank_guesses_reveal_nothing_and_are_not_reoffered(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")
    observed: list[dict] = []
    plan = [("3A", "ZEBRA"), ("7A", ""), ("4D", "")]  # wrong guess, blank, blank => limit 3
    index = {"i": 0}

    def choose(view: dict) -> PlayerChoice:
        observed.append(view)
        word, guess = plan[index["i"]]
        index["i"] += 1
        assert word in {item["id"] for item in view["remaining"]}
        assert all(item["pattern"] == "_" * len(item["pattern"]) for item in view["remaining"])
        return PlayerChoice(word=word, guess=guess, confidence=10)

    outcome = play_persona(core, sample_snapshot, sports, choose)
    assert len(observed) == 3  # stops immediately at the miss limit
    assert [a.word for a in outcome.play.attempts] == ["3A", "7A", "4D"]
    assert [a.guess for a in outcome.play.attempts] == ["ZEBRA", "", ""]
    assert outcome.play.words_solved == 0
    assert outcome.play.gave_up is True
    assert "3A" not in {item["id"] for item in observed[1]["remaining"]}
    assert {"3A", "7A"}.issubset({item["id"] for item in observed[2]["remaining"]}) is False


def test_streak_resets_on_correct_and_all_words_can_finish_without_give_up(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    ent = get_persona("entertainment_fan")  # limit 4
    plan = [
        ("1D", ""),        # miss, streak 1
        ("2D", "WRONG"),   # miss, streak 2
        ("3A", "ALBUM"),   # correct, streak 0
        ("4D", ""),        # miss, streak 1
        ("5D", "MEDAL"),   # correct
        ("6D", "MERGER"),  # correct
        ("7A", "ACTOR"),   # correct
        ("8A", "SINGER"),  # correct
    ]
    iterator = iter(plan)

    def choose(view: dict) -> PlayerChoice:
        word, guess = next(iterator)
        assert word in {item["id"] for item in view["remaining"]}
        return PlayerChoice(word=word, guess=guess, confidence=50)

    outcome = play_persona(core, sample_snapshot, ent, choose)
    assert len(outcome.play.attempts) == 8
    assert outcome.play.words_solved == 5
    assert outcome.play.gave_up is False
    assert [t.streak_after for t in outcome.traces] == [1, 2, 0, 1, 0, 0, 0, 0]


def test_sports_fan_streak_reset_prevents_early_give_up(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")  # limit 3
    # miss, miss, correct, miss, miss, correct, miss, miss => max streak 2, no give-up, 8 attempts
    plan = [
        ("3A", ""),
        ("7A", ""),
        ("1D", "TRAILER"),
        ("4D", ""),
        ("8A", ""),
        ("2D", "WICKET"),
        ("5D", ""),
        ("6D", ""),
    ]
    iterator = iter(plan)

    def choose(view: dict) -> PlayerChoice:
        word, guess = next(iterator)
        return PlayerChoice(word=word, guess=guess, confidence=50)

    outcome = play_persona(core, sample_snapshot, sports, choose)
    assert len(outcome.play.attempts) == 8
    assert outcome.play.words_solved == 2
    assert outcome.play.gave_up is False
    assert max(t.streak_after for t in outcome.traces) == 2


def test_limit_reached_on_last_word_marks_gave_up(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")  # limit 3
    # Solve first five, miss last three -> limit reached on the 8th attempt.
    plan = [
        ("2D", "WICKET"),
        ("5D", "MEDAL"),
        ("1D", "TRAILER"),
        ("3A", "ALBUM"),
        ("7A", "ACTOR"),
        ("8A", ""),
        ("4D", ""),
        ("6D", ""),
    ]
    iterator = iter(plan)

    def choose(view: dict) -> PlayerChoice:
        word, guess = next(iterator)
        return PlayerChoice(word=word, guess=guess, confidence=50)

    outcome = play_persona(core, sample_snapshot, sports, choose)
    assert len(outcome.play.attempts) == 8
    assert outcome.play.words_solved == 5
    assert outcome.play.gave_up is True
    assert outcome.traces[-1].streak_after == 3


def test_invalid_choice_word_is_rejected(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")
    with pytest.raises(PlayerChoiceError):
        play_persona(
            core,
            sample_snapshot,
            sports,
            lambda view: PlayerChoice(word="9Z", guess="", confidence=0),
        )
