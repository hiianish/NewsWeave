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


def test_schemas_package_layout_and_reexports():
    import newsweave.schemas as schemas_pkg
    from newsweave.schemas import common, llm, news, puzzle, state

    for name in (
        "Puzzle",
        "PuzzleCore",
        "NewsSnapshot",
        "CandidateBatch",
        "CandidateProposal",
        "ClueDraft",
        "ClueJudgement",
        "SmokeReply",
        "CreatorState",
        "Policy",
        "RoundRecord",
        "RunManifest",
        "validate_canonical_date",
    ):
        assert hasattr(schemas_pkg, name), name
    assert common.GRID_SIZE == 9
    assert puzzle.Puzzle is schemas_pkg.Puzzle
    assert news.NewsSnapshot is schemas_pkg.NewsSnapshot
    assert state.CreatorState is schemas_pkg.CreatorState
    assert llm.CandidateBatch is schemas_pkg.CandidateBatch


def test_llm_structured_output_schemas_validate_and_forbid_extra_fields():
    from newsweave.schemas.llm import (
        CandidateBatch,
        CandidateProposal,
        ClueDraft,
        ClueJudgement,
        SmokeReply,
    )

    proposal = CandidateProposal(
        answer="TRAILER",
        article_id="guardian:film/1",
        evidence_quote="Space drama trailer breaks record",
        suggested_basis="headline",
        proper_noun=False,
        salience=5,
        clueability=4,
    )
    batch = CandidateBatch(candidates=[proposal])
    assert batch.candidates[0].answer == "TRAILER"

    with pytest.raises(ValidationError):
        CandidateProposal(**{**proposal.model_dump(), "salience": 6})
    with pytest.raises(ValidationError):
        CandidateBatch.model_validate({"candidates": [proposal.model_dump()], "extra": 1})
    with pytest.raises(ValidationError):
        CandidateProposal(**{**proposal.model_dump(), "suggested_basis": "either"})

    draft = ClueDraft(
        clue="Two-minute preview that broke a viewing record",
        basis="headline",
        evidence_quote="Space drama trailer breaks record",
        answer_in_headline=True,
    )
    assert draft.basis == "headline"
    with pytest.raises(ValidationError):
        ClueDraft(**{**draft.model_dump(), "unexpected": True})

    judgement = ClueJudgement(
        accuracy=2,
        fairness=2,
        nontriviality=2,
        clarity_interest=2,
        basis_judged="headline",
        reason="accurate",
    )
    assert judgement.accuracy == 2
    with pytest.raises(ValidationError):
        ClueJudgement(**{**judgement.model_dump(), "accuracy": 3})
    with pytest.raises(ValidationError):
        ClueJudgement(**{**judgement.model_dump(), "reason": ""})

    assert SmokeReply(ok=True, note="ready").ok is True
    with pytest.raises(ValidationError):
        SmokeReply(ok=True, note="ready", extra=1)
