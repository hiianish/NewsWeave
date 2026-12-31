from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from newsweave.schemas import (
    CreatorState,
    ImmutableBlock,
    MetaPatch,
    PatchChange,
    PersonaConfig,
    Policy,
    Puzzle,
    PuzzleCore,
)


def test_sample_roundtrips_through_puzzle_schema(sample_data):
    puzzle = Puzzle.model_validate(sample_data)
    assert puzzle.model_dump(mode="json") == sample_data
    core = PuzzleCore.model_validate({k: v for k, v in sample_data.items() if k != "plays"})
    assert len(core.words) == 8


def test_puzzle_schema_rejects_extra_fields(sample_data):
    p = copy.deepcopy(sample_data)
    p["debug"] = True
    with pytest.raises(ValidationError):
        Puzzle.model_validate(p)


def test_puzzle_schema_rejects_bad_values(sample_data):
    cases = []
    p = copy.deepcopy(sample_data)
    p["words"][0]["clue"] = "   "
    cases.append(p)

    p = copy.deepcopy(sample_data)
    p["words"][0]["answer"] = "Trailer"
    cases.append(p)

    p = copy.deepcopy(sample_data)
    p["plays"][0]["attempts"][0]["guess"] = "wicket"
    cases.append(p)

    p = copy.deepcopy(sample_data)
    p["words"][0]["source"]["published_date"] = "2026-12-29"
    cases.append(p)

    p = copy.deepcopy(sample_data)
    p["plays"] = p["plays"][:2]
    cases.append(p)

    p = copy.deepcopy(sample_data)
    p["plays"][2] = copy.deepcopy(p["plays"][0])
    cases.append(p)

    p = copy.deepcopy(sample_data)
    p["grid"][0] = p["grid"][0][:-1]
    cases.append(p)

    for broken in cases:
        with pytest.raises(ValidationError):
            Puzzle.model_validate(broken)


def test_creator_state_roundtrip():
    immutable = ImmutableBlock(
        personas={
            "sports_fan": PersonaConfig(topic="sports", miss_limit=3),
            "entertainment_fan": PersonaConfig(topic="entertainment", miss_limit=4),
            "current_affairs_fan": PersonaConfig(topic="current_affairs", miss_limit=6),
        },
        player_manifest_hash="a" * 64,
        validator_sha256="b" * 64,
        date_plan_hash="c" * 64,
    )
    state = CreatorState(
        version=0,
        label="v0",
        immutable=immutable,
        policy=Policy(
            topic_target={"sports": 3, "entertainment": 3, "current_affairs": 2, "other": 0},
            body_basis_target={"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 0},
        ),
    )
    assert state.policy.selection_weights["salience"] == 0.35
    assert state.guidance == {"candidate_miner": "", "selector": "", "clue_writer": ""}
    dumped = state.model_dump(mode="json")
    again = CreatorState.model_validate(dumped)
    assert again == state


def test_meta_patch_schema():
    patch = MetaPatch(
        diagnosis="sports fan below band",
        hypothesis="more body-basis sports words help",
        changes=[PatchChange(op="append", path="/lessons", value="use lead facts")],
        expected_effect={"sports_fan": "+1"},
    )
    assert patch.changes[0].path == "/lessons"
    with pytest.raises(ValidationError):
        PatchChange(op="set", path="/lessons", value="x")
