from __future__ import annotations

import copy
import json

import pytest

from newsweave.schemas import CreatorState, MetaPatch, PatchChange
from newsweave.state import (
    PatchError,
    StateIntegrityError,
    apply_patch,
    build_initial_state,
    diff_states,
    load_state,
    save_state,
    verify_state_hash,
)

HASHES = {"player_manifest_hash": "a" * 64, "date_plan_hash": "b" * 64, "validator_hash": "c" * 64}


def initial_state() -> CreatorState:
    return build_initial_state(**HASHES)


def patch(changes: list[dict], **kwargs) -> MetaPatch:
    return MetaPatch(
        diagnosis=kwargs.get("diagnosis", "diagnosis"),
        hypothesis=kwargs.get("hypothesis", "hypothesis"),
        changes=[PatchChange(**c) for c in changes],
        expected_effect=kwargs.get("expected_effect", {"sports_fan": "-1"}),
    )


def apply(state: CreatorState, changes: list[dict], **kwargs):
    return apply_patch(state, patch(changes, **kwargs))


def test_initial_state_v0_and_hash():
    state = initial_state()
    assert state.version == 0 and state.label == "v0" and state.parent_hash is None
    assert state.policy.topic_target == {"sports": 3, "entertainment": 3, "current_affairs": 2, "other": 0}
    assert state.policy.body_basis_target == {"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 0}
    assert state.immutable.player_manifest_hash == "a" * 64
    assert state.immutable.validator_sha256 == "c" * 64
    assert state.immutable.date_plan_hash == "b" * 64
    assert state.immutable.target_band == (5, 6)
    assert state.immutable.personas["sports_fan"].miss_limit == 3
    assert len(state.hash) == 64
    verify_state_hash(state)


def test_state_save_load_and_tamper_detection(tmp_path):
    state = initial_state()
    path = save_state(state, tmp_path / "state" / "v0.json")
    loaded = load_state(path)
    assert loaded == state

    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["policy"]["topic_target"]["sports"] = 4
    path.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(StateIntegrityError):
        load_state(path)


def test_valid_patch_from_worked_example():
    state = initial_state()
    new_state, diffs = apply(
        state,
        [
            {"op": "replace", "path": "/policy/topic_target/current_affairs", "value": 1},
            {"op": "replace", "path": "/policy/topic_target/other", "value": 1},
            {"op": "replace", "path": "/policy/body_basis_target/entertainment", "value": 2},
            {"op": "append", "path": "/lessons", "value": "Prefer body-only facts when everyone solves too many."},
        ],
    )
    assert new_state.version == 1 and new_state.label == "v1"
    assert new_state.parent_hash == state.hash
    assert new_state.hash != state.hash
    verify_state_hash(new_state)
    assert new_state.policy.topic_target == {"sports": 3, "entertainment": 3, "current_affairs": 1, "other": 1}
    assert new_state.policy.body_basis_target["entertainment"] == 2
    assert new_state.lessons == ["Prefer body-only facts when everyone solves too many."]
    assert new_state.immutable == state.immutable
    paths = {d["path"] for d in diffs}
    assert "policy.topic_target.current_affairs" in paths
    assert "policy.topic_target.other" in paths
    assert "policy.body_basis_target.entertainment" in paths
    assert "lessons" in paths
    old_ca = next(d for d in diffs if d["path"] == "policy.topic_target.current_affairs")
    assert old_ca["old"] == 2 and old_ca["new"] == 1


def test_noop_patch_increments_version_without_changing_content():
    state = initial_state()
    new_state, diffs = apply(state, [])
    assert new_state.version == 1 and new_state.label == "v1"
    assert new_state.parent_hash == state.hash
    assert new_state.policy == state.policy
    assert new_state.guidance == state.guidance
    assert new_state.lessons == state.lessons
    assert new_state.hash != state.hash
    assert diffs == []
    assert diff_states(state, new_state) == []


@pytest.mark.parametrize(
    "changes",
    [
        # topic target must still sum to 8
        [{"op": "replace", "path": "/policy/topic_target/sports", "value": 4}],
        # body basis cannot exceed topic target
        [{"op": "replace", "path": "/policy/body_basis_target/sports", "value": 4}],
        # other can never be body-basis
        [{"op": "replace", "path": "/policy/body_basis_target/other", "value": 1}],
        # weights must still sum to 1.0
        [{"op": "replace", "path": "/policy/selection_weights/salience", "value": 0.9}],
        # gimmicks must remain false
        [{"op": "replace", "path": "/policy/clue_style/gimmicks", "value": True}],
        # out of range values
        [{"op": "replace", "path": "/policy/clue_style/max_words", "value": 30}],
        [{"op": "replace", "path": "/policy/retry_budget/clue_rewrites", "value": 0}],
        [{"op": "replace", "path": "/policy/retry_budget/layout_restarts", "value": 100}],
        # immutable / unknown paths
        [{"op": "replace", "path": "/immutable/target_band", "value": [1, 8]}],
        [{"op": "replace", "path": "/policy/topic_target/weather", "value": 1}],
        [{"op": "replace", "path": "/policy/nope/x", "value": 1}],
        [{"op": "replace", "path": "/guidance/nope", "value": "x"}],
        [{"op": "replace", "path": "/guidance/selector", "value": "Prefer short words."}],
        # wrong ops
        [{"op": "append", "path": "/policy/topic_target/other", "value": 1}],
        [{"op": "remove", "path": "/lessons", "value": "not present"}],
        # types and bounds
        [{"op": "replace", "path": "/policy/topic_target/other", "value": True}],
        [{"op": "replace", "path": "/policy/topic_target/other", "value": -1}],
        [{"op": "replace", "path": "/policy/selection_weights/salience", "value": 1.5}],
        [{"op": "replace", "path": "/guidance/clue_writer", "value": "x" * 801}],
        [{"op": "append", "path": "/lessons", "value": "x" * 241}],
        # too many changes
        [{"op": "append", "path": "/lessons", "value": f"lesson {i}"} for i in range(6)],
    ],
)
def test_invalid_patches_are_rejected(changes):
    state = initial_state()
    with pytest.raises(PatchError):
        apply(state, changes)


def test_weight_changes_must_keep_sum_one():
    state = initial_state()
    new_state, diffs = apply(
        state,
        [
            {"op": "replace", "path": "/policy/selection_weights/salience", "value": 0.30},
            {"op": "replace", "path": "/policy/selection_weights/clueability", "value": 0.30},
        ],
    )
    assert new_state.policy.selection_weights["salience"] == 0.30
    assert new_state.policy.selection_weights["clueability"] == 0.30
    assert abs(sum(new_state.policy.selection_weights.values()) - 1.0) < 1e-9
    assert {d["path"] for d in diffs} == {
        "policy.selection_weights.salience",
        "policy.selection_weights.clueability",
    }


def test_guidance_lessons_and_clue_style_edits():
    state = initial_state()
    new_state, _ = apply(
        state,
        [
            {"op": "replace", "path": "/policy/clue_style/max_words", "value": 14},
            {"op": "replace", "path": "/policy/clue_style/paraphrase", "value": "high"},
            {"op": "replace", "path": "/policy/retry_budget/clue_rewrites", "value": 2},
            {"op": "replace", "path": "/guidance/clue_writer", "value": "Prefer lead-paragraph facts."},
            {"op": "append", "path": "/lessons", "value": "Avoid literal headline answers."},
        ],
    )
    assert new_state.policy.clue_style["max_words"] == 14
    assert new_state.policy.clue_style["paraphrase"] == "high"
    assert new_state.policy.retry_budget["clue_rewrites"] == 2
    assert new_state.guidance["clue_writer"] == "Prefer lead-paragraph facts."
    assert new_state.lessons == ["Avoid literal headline answers."]

    with pytest.raises(PatchError):
        apply(new_state, [{"op": "append", "path": "/lessons", "value": "avoid literal headline answers."}])

    removed, _ = apply(new_state, [{"op": "remove", "path": "/lessons", "value": "Avoid literal headline answers."}])
    assert removed.lessons == []


def test_guidance_can_be_cleared_and_lessons_capped_at_twelve():
    state = initial_state()
    with_guidance, _ = apply(state, [{"op": "replace", "path": "/guidance/clue_writer", "value": "hello"}])
    cleared, _ = apply(with_guidance, [{"op": "replace", "path": "/guidance/clue_writer", "value": ""}])
    assert cleared.guidance["clue_writer"] == ""

    current = state
    for i in range(12):
        current, _ = apply(current, [{"op": "append", "path": "/lessons", "value": f"lesson {i}"}])
    assert len(current.lessons) == 12
    with pytest.raises(PatchError):
        apply(current, [{"op": "append", "path": "/lessons", "value": "one too many"}])


def test_immutable_block_cannot_be_changed_via_state_copy():
    state = initial_state()
    bad = copy.deepcopy(state)
    bad.immutable.target_band = (1, 8)
    with pytest.raises(StateIntegrityError):
        verify_state_hash(bad)
