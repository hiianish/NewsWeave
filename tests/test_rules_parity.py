from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from newsweave.validation.rules import check_puzzle_dict, check_puzzle_safe, derive_runs

ROOT = Path(__file__).resolve().parents[1]

_spec = importlib.util.spec_from_file_location("official_check_puzzle", ROOT / "check_puzzle.py")
official = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(official)


def official_safe(p):
    try:
        return official.check(p)
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        return [f"bad format: {type(exc).__name__}: {exc}"]


def load_sample() -> dict:
    return json.loads((ROOT / "sample_puzzle.json").read_text(encoding="utf-8"))


def mutate_sample(fn) -> dict:
    p = load_sample()
    fn(p)
    return p


def set_play_guess(p, persona, index, guess):
    play = next(x for x in p["plays"] if x["persona"] == persona)
    play["attempts"][index]["guess"] = guess


def mutate(name: str):
    def deco(fn):
        fn._mutation_name = name
        return fn

    return deco


@mutate("valid_sample")
def m_valid(p):
    pass


@mutate("grid_row_count")
def m_grid_rows(p):
    p["grid"] = p["grid"][:-1]


@mutate("grid_row_width")
def m_grid_width(p):
    p["grid"][0] = p["grid"][0][:-1]


@mutate("grid_bad_char")
def m_grid_char(p):
    p["grid"][0] = "T#####W#?"


@mutate("isolated_cell_disconnects")
def m_disconnected(p):
    p["grid"][1] = "R#####I#A"


@mutate("missing_word")
def m_missing_word(p):
    p["words"] = p["words"][:-1]


@mutate("duplicate_answer")
def m_duplicate_answer(p):
    p["words"][7]["answer"] = p["words"][0]["answer"]


@mutate("wrong_row")
def m_wrong_row(p):
    p["words"][0]["row"] = 2


@mutate("wrong_direction")
def m_wrong_direction(p):
    p["words"][0]["direction"] = "across"


@mutate("duplicate_word_id")
def m_duplicate_id(p):
    p["words"][1]["id"] = p["words"][0]["id"]


@mutate("short_answer")
def m_short_answer(p):
    p["words"][2]["answer"] = "AL"


@mutate("unknown_topic")
def m_topic(p):
    p["words"][0]["topic"] = "weather"


@mutate("clue_contains_answer")
def m_clue_leak(p):
    p["words"][0]["clue"] = "A trailer for a space drama"


@mutate("clue_contains_answer_across_words")
def m_clue_boundary(p):
    p["words"][6]["clue"] = "The factory tour drew crowds."


@mutate("bad_source_url")
def m_bad_url(p):
    p["words"][0]["source"]["url"] = "ftp://example.com/news/story"


@mutate("source_date_mismatch")
def m_source_date(p):
    p["words"][0]["source"]["published_date"] = "2026-12-29"


@mutate("bad_news_date")
def m_news_date(p):
    p["news_date"] = "2026-13-01"


@mutate("empty_puzzle_id")
def m_puzzle_id(p):
    p["puzzle_id"] = ""


@mutate("missing_persona")
def m_missing_persona(p):
    p["plays"] = p["plays"][:-1]


@mutate("duplicate_persona")
def m_duplicate_persona(p):
    p["plays"].append(copy.deepcopy(p["plays"][0]))


@mutate("unknown_word_in_attempt")
def m_unknown_word(p):
    p["plays"][0]["attempts"][0]["word"] = "9Z"


@mutate("kept_playing_after_giving_up")
def m_kept_playing(p):
    p["plays"][0]["attempts"].append({"word": "6D", "guess": "MERGER"})


@mutate("wrong_gave_up")
def m_gave_up(p):
    p["plays"][0]["gave_up"] = False


@mutate("wrong_words_solved")
def m_words_solved(p):
    p["plays"][0]["words_solved"] = 6


@mutate("structured_words_is_none")
def m_words_none(p):
    p["words"] = None


MUTATIONS = [
    m_valid,
    m_grid_rows,
    m_grid_width,
    m_grid_char,
    m_disconnected,
    m_missing_word,
    m_duplicate_answer,
    m_wrong_row,
    m_wrong_direction,
    m_duplicate_id,
    m_short_answer,
    m_topic,
    m_clue_leak,
    m_clue_boundary,
    m_bad_url,
    m_source_date,
    m_news_date,
    m_puzzle_id,
    m_missing_persona,
    m_duplicate_persona,
    m_unknown_word,
    m_kept_playing,
    m_gave_up,
    m_words_solved,
    m_words_none,
]


@pytest.mark.parametrize("mutation", MUTATIONS, ids=lambda fn: fn._mutation_name)
def test_mirror_matches_official_checker(mutation):
    puzzle = mutate_sample(mutation)
    expected = official_safe(puzzle)
    actual = check_puzzle_safe(puzzle)
    assert sorted(actual) == sorted(expected)


def test_sample_passes_both():
    sample = load_sample()
    assert official.check(sample) == []
    assert check_puzzle_dict(sample) == []
    assert check_puzzle_safe(sample) == []


def test_invalid_mutations_actually_fail():
    for mutation in MUTATIONS:
        if mutation is m_valid:
            continue
        puzzle = mutate_sample(mutation)
        assert official_safe(puzzle), f"{mutation._mutation_name} unexpectedly passed"


def test_derive_runs_matches_sample_words():
    sample = load_sample()
    runs = derive_runs(sample["grid"])
    listed = {
        w["id"]: (w["direction"], w["row"], w["col"], w["answer"]) for w in sample["words"]
    }
    assert runs == listed
    assert len(runs) == 8


def test_boundary_leak_example_is_real():
    puzzle = mutate_sample(m_clue_boundary)
    errors = check_puzzle_dict(puzzle)
    assert "7A: clue contains the answer" in errors
