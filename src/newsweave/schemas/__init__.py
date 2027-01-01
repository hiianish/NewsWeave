"""Pydantic contracts used across NewsWeave (all schema modules re-exported here).

Layout:
- ``schemas.common``  — type aliases, constants, date validator
- ``schemas.puzzle``  — puzzle / play contracts (final submission shape)
- ``schemas.news``    — articles, news snapshots, snapshot manifests
- ``schemas.llm``     — structured-output schemas for every LLM call
- ``schemas.state``   — creator state, patches, round records, run manifests

Hard format validity of puzzle files is decided by the official ``check_puzzle.py``
(mirrored in ``newsweave.validation.rules``). Existing imports can keep using
``from newsweave.schemas import ...``.
"""

from .common import (
    GRID_SIZE,
    PERSONA_LIMITS,
    PERSONA_SPECIALTY,
    TARGET_BAND,
    TOPIC_ORDER,
    WORD_COUNT,
    Direction,
    Persona,
    Topic,
    validate_canonical_date,
)
from .llm import (
    CandidateBatch,
    CandidateProposal,
    ClueDraft,
    ClueJudgement,
    SmokeReply,
)
from .news import Article, NewsSnapshot, RawFileEntry, SnapshotManifest
from .player import PlayerChoice, PlayerManifest, PlayerModelSpec, PlayerPersonaSpec
from .puzzle import (
    PlayAttempt,
    PlayLog,
    Puzzle,
    PuzzleCore,
    PuzzleWord,
    Source,
)
from .state import (
    CreatorState,
    ImmutableBlock,
    MetaPatch,
    OutcomeCell,
    PatchChange,
    PersonaConfig,
    Policy,
    RoundMetaSummary,
    RoundMetrics,
    RoundRecord,
    RunManifest,
    StateRef,
    default_clue_style,
    default_retry_budget,
    default_selection_weights,
)

__all__ = [
    "GRID_SIZE",
    "PERSONA_LIMITS",
    "PERSONA_SPECIALTY",
    "TARGET_BAND",
    "TOPIC_ORDER",
    "WORD_COUNT",
    "Article",
    "CandidateBatch",
    "CandidateProposal",
    "ClueDraft",
    "ClueJudgement",
    "CreatorState",
    "Direction",
    "ImmutableBlock",
    "MetaPatch",
    "NewsSnapshot",
    "OutcomeCell",
    "PatchChange",
    "Persona",
    "PersonaConfig",
    "PlayAttempt",
    "PlayLog",
    "PlayerChoice",
    "PlayerManifest",
    "PlayerModelSpec",
    "PlayerPersonaSpec",
    "Policy",
    "Puzzle",
    "PuzzleCore",
    "PuzzleWord",
    "RawFileEntry",
    "RoundMetaSummary",
    "RoundMetrics",
    "RoundRecord",
    "RunManifest",
    "SmokeReply",
    "SnapshotManifest",
    "Source",
    "StateRef",
    "Topic",
    "default_clue_style",
    "default_retry_budget",
    "default_selection_weights",
    "validate_canonical_date",
]
