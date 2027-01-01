"""Frozen player engine: deterministic turn loop, reveals, give-up and play logs."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..config import LLMConfig
from ..llm import LLMClient, make_session_id
from ..schemas import (
    NewsSnapshot,
    PlayAttempt,
    PlayerChoice,
    PlayLog,
    Puzzle,
    PuzzleCore,
)
from ..schemas.player import PlayerManifest
from .manifest import verify_player_manifest
from .personas import PERSONA_ORDER, Persona, get_persona, ordered_personas
from .solver import PlayerChoiceError, make_llm_chooser
from .view import build_turn_view, view_hash

_GUESS_RE = re.compile(r"^[A-Z]*$")


class PlayerError(RuntimeError):
    """Raised when a puzzle cannot be played by the frozen player."""


@dataclass
class TurnTrace:
    word: str
    guess: str
    confidence: int
    pattern_seen: str
    revealed_letters: int
    correct: bool
    streak_after: int
    view_hash: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "word": self.word,
            "guess": self.guess,
            "confidence": self.confidence,
            "pattern_seen": self.pattern_seen,
            "revealed_letters": self.revealed_letters,
            "correct": self.correct,
            "streak_after": self.streak_after,
            "view_hash": self.view_hash,
        }


@dataclass
class PlayOutcome:
    play: PlayLog
    traces: list[TurnTrace] = field(default_factory=list)


@dataclass
class PlayBundle:
    puzzle: Puzzle
    plays: list[PlayLog]
    traces: dict[str, list[TurnTrace]]
    player_manifest_hash: str

    def to_spec_dict(self) -> dict[str, Any]:
        """Exact final puzzle shape (no internal traces)."""
        return self.puzzle.model_dump(mode="json")

    def traces_dict(self) -> dict[str, Any]:
        return {
            "player_manifest_hash": self.player_manifest_hash,
            "puzzle_id": self.puzzle.puzzle_id,
            "news_date": self.puzzle.news_date,
            "traces": {
                persona: [trace.as_dict() for trace in traces]
                for persona, traces in self.traces.items()
            },
        }


def play_persona(
    puzzle: PuzzleCore,
    snapshot: NewsSnapshot,
    persona: Persona,
    chooser: Callable[[dict[str, Any]], PlayerChoice],
) -> PlayOutcome:
    """Run the deterministic sequential turn loop for one persona on one puzzle."""
    words_by_id = {word.id: word for word in puzzle.words}
    solved: set[str] = set()
    attempted: set[str] = set()
    attempts: list[PlayAttempt] = []
    traces: list[TurnTrace] = []
    streak = 0

    while len(attempted) < len(puzzle.words) and streak < persona.miss_limit:
        view = build_turn_view(puzzle, snapshot, persona, solved, attempted, streak)
        remaining_by_id = {item["id"]: item for item in view["remaining"]}
        choice = chooser(view)
        if not isinstance(choice, PlayerChoice):
            raise PlayerChoiceError("chooser must return a PlayerChoice")
        if choice.word not in remaining_by_id:
            raise PlayerChoiceError(
                f"{persona.name}: choice {choice.word!r} is not a remaining word"
            )
        if not _GUESS_RE.fullmatch(choice.guess):
            raise PlayerChoiceError(f"{persona.name}: guess must be empty or uppercase A-Z")

        word = words_by_id[choice.word]
        pattern = remaining_by_id[word.id]["pattern"]
        attempted.add(word.id)
        attempts.append(PlayAttempt(word=word.id, guess=choice.guess))
        correct = choice.guess == word.answer
        if correct:
            solved.add(word.id)
            streak = 0
        else:
            streak += 1
        traces.append(
            TurnTrace(
                word=word.id,
                guess=choice.guess,
                confidence=choice.confidence,
                pattern_seen=pattern,
                revealed_letters=sum(ch != "_" for ch in pattern),
                correct=correct,
                streak_after=streak,
                view_hash=view_hash(view),
            )
        )

    play = PlayLog(
        persona=persona.name,  # type: ignore[arg-type]
        attempts=attempts,
        gave_up=streak >= persona.miss_limit,
        words_solved=len(solved),
    )
    return PlayOutcome(play=play, traces=traces)


def play_puzzle(
    puzzle: PuzzleCore,
    snapshot: NewsSnapshot,
    *,
    client: LLMClient,
    llm_config: LLMConfig,
    manifest: PlayerManifest,
) -> PlayBundle:
    """Verify the frozen manifest, play all three personas, and attach spec-exact plays."""
    if snapshot.news_date != puzzle.news_date:
        raise PlayerError(
            f"snapshot news_date ({snapshot.news_date}) does not match puzzle news_date ({puzzle.news_date})"
        )
    verify_player_manifest(manifest, player_model=llm_config.player)
    available_urls = {article.url for article in snapshot.articles}
    missing = [word.id for word in puzzle.words if word.source.url not in available_urls]
    if missing:
        raise PlayerError(f"source articles missing from snapshot for words: {', '.join(missing)}")

    outcome_by_persona: dict[str, PlayOutcome] = {}
    for name in PERSONA_ORDER:
        persona = get_persona(name)
        chooser = make_llm_chooser(
            client,
            llm_config.player,
            persona,
            session_id=make_session_id(f"player-{puzzle.news_date}-{name}"),
        )
        outcome_by_persona[name] = play_persona(puzzle, snapshot, persona, chooser)

    plays = [outcome_by_persona[name].play for name in PERSONA_ORDER]
    full_payload = {
        **puzzle.model_dump(mode="json"),
        "plays": [play.model_dump(mode="json") for play in plays],
    }
    full_puzzle = Puzzle.model_validate(full_payload)
    return PlayBundle(
        puzzle=full_puzzle,
        plays=plays,
        traces={name: outcome_by_persona[name].traces for name in PERSONA_ORDER},
        player_manifest_hash=manifest.manifest_hash,
    )


__all__ = [
    "PlayBundle",
    "PlayOutcome",
    "PlayerError",
    "TurnTrace",
    "ordered_personas",
    "play_persona",
    "play_puzzle",
]
