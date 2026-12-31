from __future__ import annotations

import pytest

from newsweave.creator.layout import solve_layout
from newsweave.creator.models import LayoutError
from newsweave.validation.rules import derive_runs

SAMPLE_WORDS = ["TRAILER", "WICKET", "ALBUM", "BUDGET", "MEDAL", "MERGER", "ACTOR", "SINGER"]


def assert_solution_matches_checker_rules(solution, words):
    assert len(solution.grid) == 9
    assert all(len(row) == 9 for row in solution.grid)
    assert len(solution.placements) == 8
    runs = derive_runs(solution.grid)
    expected = {(p.direction, p.row, p.col, p.answer) for p in solution.placements}
    assert set(runs.values()) == expected
    assert len(runs) == 8
    assert {p.answer for p in solution.placements} == set(words)
    # planarity / numbering format
    assert [p.id for p in solution.placements] == [f"{int(p.id[:-1])}{p.id[-1]}" for p in solution.placements]
    assert all(p.id[-1] in "AD" for p in solution.placements)
    assert all(1 <= p.row <= 9 and 1 <= p.col <= 9 for p in solution.placements)


def test_solves_sample_words_with_valid_checker_rules():
    solution = solve_layout(SAMPLE_WORDS)
    assert solution is not None
    assert_solution_matches_checker_rules(solution, SAMPLE_WORDS)


def test_solves_another_word_set_and_is_deterministic():
    words = ["CRICKET", "TROPHY", "STRIKER", "SENATE", "TARIFF", "ROBOT", "CONCERT", "PAINTER"]
    first = solve_layout(words)
    second = solve_layout(words)
    assert first is not None and second is not None
    assert first.grid == second.grid
    assert first.placements == second.placements
    assert_solution_matches_checker_rules(first, words)


def test_unsolvable_word_set_returns_none():
    words = ["ZZZZZ", "YYYYY", "XXXXX", "WWWWW", "VVVVV", "UUUUU", "TTTTT", "SSSSS"]
    assert solve_layout(words, max_nodes=5_000) is None


def test_layout_input_validation():
    with pytest.raises(LayoutError):
        solve_layout(SAMPLE_WORDS[:7])
    with pytest.raises(LayoutError):
        solve_layout([*SAMPLE_WORDS[:7], "TRAILER"])
    with pytest.raises(LayoutError):
        solve_layout([*SAMPLE_WORDS[:7], "AB"])
    with pytest.raises(LayoutError):
        solve_layout([*SAMPLE_WORDS[:7], "TRAILERS!"])
    with pytest.raises(LayoutError):
        solve_layout([*SAMPLE_WORDS[:7], "TOO-LONG-WORD"])
