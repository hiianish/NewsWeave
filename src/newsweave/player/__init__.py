"""Frozen player: personas, access-controlled views, sequential solver, simulator, manifest."""

from .manifest import (
    ATTEMPT_POLICY,
    REVEAL_RULE,
    PlayerManifestError,
    build_player_manifest,
    ensure_frozen_manifest,
    load_player_manifest,
    save_player_manifest,
    verify_player_manifest,
)
from .personas import PERSONA_ORDER, PERSONAS, Persona, get_persona, ordered_personas
from .simulator import (
    PlayBundle,
    PlayerError,
    PlayOutcome,
    TurnTrace,
    play_persona,
    play_puzzle,
)
from .solver import (
    MAX_CHOICE_ATTEMPTS,
    PlayerChoiceError,
    build_player_messages,
    make_llm_chooser,
)
from .view import PlayerViewError, build_turn_view, revealed_pattern, view_hash, word_cells

__all__ = [
    "ATTEMPT_POLICY",
    "MAX_CHOICE_ATTEMPTS",
    "PERSONAS",
    "PERSONA_ORDER",
    "REVEAL_RULE",
    "Persona",
    "PlayBundle",
    "PlayOutcome",
    "PlayerChoiceError",
    "PlayerError",
    "PlayerManifestError",
    "PlayerViewError",
    "TurnTrace",
    "build_player_manifest",
    "build_player_messages",
    "build_turn_view",
    "ensure_frozen_manifest",
    "get_persona",
    "load_player_manifest",
    "make_llm_chooser",
    "ordered_personas",
    "play_persona",
    "play_puzzle",
    "revealed_pattern",
    "save_player_manifest",
    "verify_player_manifest",
    "view_hash",
    "word_cells",
]
