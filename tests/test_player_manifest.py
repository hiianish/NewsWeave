from __future__ import annotations

import copy
from pathlib import Path

import pytest

from newsweave.config import load_config
from newsweave.player import (
    ATTEMPT_POLICY,
    REVEAL_RULE,
    PlayerManifestError,
    build_player_manifest,
    ensure_frozen_manifest,
    load_player_manifest,
    save_player_manifest,
    verify_player_manifest,
)

ROOT = Path(__file__).resolve().parents[1]
RELEASE = load_config(ROOT / "configs" / "release.yaml")


def test_manifest_hash_commits_player_definition():
    manifest = build_player_manifest(RELEASE.llm.player)
    assert manifest.schema_version == 1
    assert manifest.attempt_policy == ATTEMPT_POLICY == "sequential_choose_next_with_crossing_letter_reveals"
    assert manifest.reveal_rule == REVEAL_RULE == "letters_of_correctly_solved_words_only"
    assert set(manifest.personas) == {"sports_fan", "entertainment_fan", "current_affairs_fan"}
    assert manifest.personas["sports_fan"].topic == "sports"
    assert manifest.personas["sports_fan"].miss_limit == 3
    assert manifest.personas["entertainment_fan"].miss_limit == 4
    assert manifest.personas["current_affairs_fan"].miss_limit == 6
    assert manifest.model.model == "claude-haiku-5-5"
    assert manifest.model.effort == "low"
    assert manifest.model.temperature is None
    assert "player/view.py" in manifest.code_hashes
    assert "player/simulator.py" in manifest.code_hashes
    assert "player/solver.py" in manifest.code_hashes
    assert "schemas/player.py" in manifest.code_hashes
    assert "llm.py" not in manifest.code_hashes
    assert "player.md" in manifest.prompt_hashes
    assert all(len(v) == 64 for v in manifest.code_hashes.values())
    assert len(manifest.manifest_hash) == 64


def test_manifest_is_deterministic_and_verifies():
    first = build_player_manifest(RELEASE.llm.player)
    second = build_player_manifest(RELEASE.llm.player)
    assert first == second
    assert verify_player_manifest(first) == first
    assert verify_player_manifest(first, player_model=RELEASE.llm.player) == first


def test_manifest_changes_with_model_settings_and_detects_mismatch():
    other_model = load_config(ROOT / "configs" / "release.yaml").llm.creator
    other = build_player_manifest(other_model)
    default = build_player_manifest(RELEASE.llm.player)
    assert other.manifest_hash != default.manifest_hash

    # A manifest frozen for one model must not verify against another model config.
    with pytest.raises(PlayerManifestError):
        verify_player_manifest(default, player_model=other_model)
    with pytest.raises(PlayerManifestError):
        verify_player_manifest(other, player_model=RELEASE.llm.player)


def test_tampered_manifest_fails_verification():
    manifest = build_player_manifest(RELEASE.llm.player)
    tampered = manifest.model_copy(update={"attempt_policy": "look_at_answers"})
    with pytest.raises(PlayerManifestError):
        verify_player_manifest(tampered)

    tampered_model = manifest.model_copy(
        update={"model": manifest.model.model_copy(update={"effort": "high"})}
    )
    with pytest.raises(PlayerManifestError):
        verify_player_manifest(tampered_model)

    changed_personas = copy.deepcopy(manifest.personas)
    changed_personas["sports_fan"].miss_limit = 6
    tampered_personas = manifest.model_copy(update={"personas": changed_personas})
    with pytest.raises(PlayerManifestError):
        verify_player_manifest(tampered_personas)


def test_ensure_frozen_manifest_creates_then_verifies_and_refuses_changes(tmp_path):
    path = tmp_path / "player" / "manifest.json"
    manifest, created = ensure_frozen_manifest(path, RELEASE.llm.player)
    assert created is True
    assert path.is_file()
    assert load_player_manifest(path) == manifest

    again, created_again = ensure_frozen_manifest(path, RELEASE.llm.player)
    assert created_again is False
    assert again.manifest_hash == manifest.manifest_hash

    # Changing the role model after freeze must fail verification.
    with pytest.raises(PlayerManifestError):
        ensure_frozen_manifest(path, RELEASE.llm.creator)

    # Tampering with the stored file must fail verification.
    bad = manifest.model_copy(update={"attempt_policy": "ordered_by_confidence"})
    save_player_manifest(bad, path)
    with pytest.raises(PlayerManifestError):
        ensure_frozen_manifest(path, RELEASE.llm.player)


def test_load_player_manifest_missing_or_invalid(tmp_path):
    with pytest.raises(PlayerManifestError):
        load_player_manifest(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(PlayerManifestError):
        load_player_manifest(bad)
