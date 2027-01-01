"""Player manifest: hash-commit everything that defines the frozen player."""

from __future__ import annotations

import hashlib
import json
from importlib import resources
from pathlib import Path

from pydantic import ValidationError

from ..config import ModelSettings
from ..schemas.player import PlayerManifest, PlayerModelSpec, PlayerPersonaSpec
from .personas import PERSONAS

PLAYER_DIR = Path(__file__).resolve().parent
ATTEMPT_POLICY = "sequential_choose_next_with_crossing_letter_reveals"
REVEAL_RULE = "letters_of_correctly_solved_words_only"


class PlayerManifestError(RuntimeError):
    """Raised when the frozen player manifest is missing, invalid or has been changed."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical_json_bytes(obj: object) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _code_hashes() -> dict[str, str]:
    hashes: dict[str, str] = {}
    for path in sorted(PLAYER_DIR.glob("*.py")):
        hashes[f"player/{path.name}"] = _sha256(path.read_bytes())
    # Player-specific schemas (PlayerChoice + manifest contracts). Shared client modules are
    # intentionally not hashed so they can evolve without invalidating the frozen player.
    hashes["schemas/player.py"] = _sha256((PLAYER_DIR.parent / "schemas" / "player.py").read_bytes())
    return dict(sorted(hashes.items()))


def _prompt_hashes() -> dict[str, str]:
    data = resources.files("newsweave.prompts").joinpath("player.md").read_bytes()
    return {"player.md": _sha256(data)}


def _model_spec(settings: ModelSettings) -> PlayerModelSpec:
    return PlayerModelSpec(
        provider="opencode-go",
        model=settings.model,
        effort=settings.effort,
        temperature=settings.temperature,
        seed=settings.seed,
        max_tokens=settings.max_tokens,
    )


def build_player_manifest(player_model: ModelSettings) -> PlayerManifest:
    """Build a manifest for the current player code, prompt, personas and model settings."""
    personas = {
        name: PlayerPersonaSpec(topic=persona.specialty, miss_limit=persona.miss_limit).model_dump(
            mode="json"
        )
        for name, persona in PERSONAS.items()
    }
    content = {
        "schema_version": 1,
        "attempt_policy": ATTEMPT_POLICY,
        "reveal_rule": REVEAL_RULE,
        "personas": personas,
        "model": _model_spec(player_model).model_dump(mode="json"),
        "code_hashes": _code_hashes(),
        "prompt_hashes": _prompt_hashes(),
    }
    manifest_hash = _sha256(_canonical_json_bytes(content))
    return PlayerManifest(**content, manifest_hash=manifest_hash)


def verify_player_manifest(
    manifest: PlayerManifest, *, player_model: ModelSettings | None = None
) -> PlayerManifest:
    """Recompute the manifest from current files/settings and compare with the stored one."""
    if player_model is not None:
        settings = player_model
    else:
        model_data = manifest.model.model_dump(exclude={"provider"})
        try:
            settings = ModelSettings.model_validate(model_data)
        except ValidationError as exc:
            raise PlayerManifestError(f"invalid model settings in player manifest: {exc}") from exc
    recomputed = build_player_manifest(settings)
    changed = [
        field
        for field in (
            "schema_version",
            "attempt_policy",
            "reveal_rule",
            "personas",
            "model",
            "code_hashes",
            "prompt_hashes",
        )
        if getattr(recomputed, field) != getattr(manifest, field)
    ]
    if changed or recomputed.manifest_hash != manifest.manifest_hash:
        detail = ", ".join(changed) if changed else "manifest_hash"
        raise PlayerManifestError(
            "player manifest verification failed (changed since freeze: "
            f"{detail}). The player must stay frozen; re-freeze only before a fresh run."
        )
    return manifest


def save_player_manifest(manifest: PlayerManifest, path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    return target


def load_player_manifest(path: str | Path) -> PlayerManifest:
    source = Path(path)
    if not source.is_file():
        raise PlayerManifestError(f"player manifest not found: {source}")
    try:
        return PlayerManifest.model_validate_json(source.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise PlayerManifestError(f"invalid player manifest at {source}: {exc}") from exc


def ensure_frozen_manifest(
    path: str | Path, player_model: ModelSettings
) -> tuple[PlayerManifest, bool]:
    """Load and verify an existing manifest, or build+save one on first freeze.

    Returns ``(manifest, created_now)``. An existing manifest that no longer matches current
    code/prompt/settings raises ``PlayerManifestError``.
    """
    target = Path(path)
    if target.exists():
        manifest = load_player_manifest(target)
        verify_player_manifest(manifest, player_model=player_model)
        return manifest, False
    manifest = build_player_manifest(player_model)
    save_player_manifest(manifest, target)
    verify_player_manifest(manifest, player_model=player_model)
    return manifest, True
