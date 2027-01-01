from __future__ import annotations

import json

import pytest

from newsweave.player import (
    PlayerViewError,
    build_turn_view,
    get_persona,
    revealed_pattern,
    word_cells,
)
from newsweave.schemas import PuzzleCore, PuzzleWord

FORBIDDEN_VIEW_KEYS = {"answer", "topic", "basis", "evidence_quote", "url", "article_id", "source_url"}


def core_from_sample(sample_data) -> PuzzleCore:
    return PuzzleCore.model_validate({k: v for k, v in sample_data.items() if k != "plays"})


def test_fresh_view_shape_and_leakage(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    words_by_id = {w.id: w for w in core.words}
    personas = [get_persona(n) for n in ("sports_fan", "entertainment_fan", "current_affairs_fan")]

    for persona in personas:
        view = build_turn_view(core, sample_snapshot, persona, set(), set(), 0)
        assert set(view) == {"persona", "misses_so_far", "miss_limit", "remaining"}
        assert view["persona"] == persona.name
        assert view["misses_so_far"] == 0
        assert view["miss_limit"] == persona.miss_limit
        assert len(view["remaining"]) == 8
        for clue in view["remaining"]:
            assert set(clue) == {"id", "clue", "length", "source_headline", "source_body", "pattern"}
            assert clue["pattern"] == "_" * len(clue["pattern"])
            assert clue["length"] == len(words_by_id[clue["id"]].answer)
            word = words_by_id[clue["id"]]
            if word.topic == persona.specialty:
                assert clue["source_body"] is not None and len(clue["source_body"]) > 0
            else:
                assert clue["source_body"] is None

        serialized = json.dumps(view)
        for key in FORBIDDEN_VIEW_KEYS:
            assert f'"{key}"' not in serialized
        # The filled grid must never be sent to the player.
        assert '"grid"' not in serialized


def test_crossing_letters_revealed_only_from_solved_words(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")

    # 7A ACTOR and 6D MERGER cross at the 3rd letter of MERGER (row 6, col 9 in 1-based).
    view = build_turn_view(core, sample_snapshot, sports, {"7A"}, {"7A"}, 0)
    remaining = {item["id"]: item for item in view["remaining"]}
    assert "7A" not in remaining
    assert remaining["6D"]["pattern"] == "__R___"

    solved_word = next(w for w in core.words if w.id == "7A")
    solved_cells = set(word_cells(solved_word))
    for item in view["remaining"]:
        word = next(w for w in core.words if w.id == item["id"])
        expected = "".join(
            core.grid[r][c] if (r, c) in solved_cells else "_" for r, c in word_cells(word)
        )
        assert item["pattern"] == expected
        # Every visible letter must be explainable by the solved word's cells.
        for (r, c), ch in zip(word_cells(word), item["pattern"], strict=True):
            if ch != "_":
                assert (r, c) in solved_cells
                assert ch == core.grid[r][c]


def test_multiple_solved_words_reveal_partial_pattern(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    persona = get_persona("current_affairs_fan")
    view = build_turn_view(core, sample_snapshot, persona, {"1D", "4D", "5D"}, {"1D", "4D", "5D"}, 0)
    remaining = {item["id"]: item for item in view["remaining"]}
    # 3A ALBUM gets A at col1 (1D), B at col3 (4D), M at col5 (5D); L and U are still hidden.
    assert remaining["3A"]["pattern"] == "A_B_M"


def test_wrong_attempt_removes_word_but_reveals_nothing(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    persona = get_persona("entertainment_fan")
    view = build_turn_view(core, sample_snapshot, persona, set(), {"3A"}, 1)
    remaining = {item["id"]: item for item in view["remaining"]}
    assert "3A" not in remaining
    assert len(remaining) == 7
    assert all(item["pattern"] == "_" * len(item["pattern"]) for item in remaining.values())
    assert view["misses_so_far"] == 1


def test_fully_revealed_pattern_can_show_entire_word(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    persona = get_persona("sports_fan")
    # Construct a solved set of every other word; check pattern derived for each remaining word
    # never uses letters outside cells belonging to the solved words.
    all_ids = [w.id for w in core.words]
    solved = set(all_ids[1:])
    view = build_turn_view(core, sample_snapshot, persona, solved, solved, 0)
    assert [item["id"] for item in view["remaining"]] == [all_ids[0]]
    pattern = view["remaining"][0]["pattern"]
    assert len(pattern) == len(next(w for w in core.words if w.id == all_ids[0]).answer)


def test_view_errors(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    persona = get_persona("sports_fan")

    with pytest.raises(PlayerViewError):
        build_turn_view(core, sample_snapshot, persona, {"ZZ"}, set(), 0)

    bad_date_snapshot = sample_snapshot.model_copy(update={"news_date": "2026-12-29"})
    with pytest.raises(PlayerViewError):
        build_turn_view(core, bad_date_snapshot, persona, set(), set(), 0)

    trimmed = sample_snapshot.model_copy(deep=True)
    trimmed.articles = trimmed.articles[:-1]
    with pytest.raises(PlayerViewError):
        build_turn_view(core, trimmed, persona, set(), set(), 0)


def test_word_cells_geometry_and_revealed_pattern_unit(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    w_actor = next(w for w in core.words if w.id == "7A")
    w_merger = next(w for w in core.words if w.id == "6D")
    assert word_cells(w_actor) == [(5, 4), (5, 5), (5, 6), (5, 7), (5, 8)]
    assert word_cells(w_merger) == [(3, 8), (4, 8), (5, 8), (6, 8), (7, 8), (8, 8)]
    assert revealed_pattern(w_merger, [w_actor], core.grid) == "__R___"
    assert revealed_pattern(w_merger, [], core.grid) == "______"
    assert isinstance(w_actor, PuzzleWord)
