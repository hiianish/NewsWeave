"""Access-controlled player turn views with crossing-letter reveals.

A view only ever contains:
- the remaining (not yet attempted) words, in puzzle order, each with clue, answer length,
  source headline, source body ONLY when the word's topic matches the persona's specialty,
  and a revealed-letter pattern computed exclusively from words the player already solved
  correctly at crossing cells;
- the persona name, current miss streak and miss limit.

It never contains answers or unrevealed grid letters of unsolved words, topic labels, basis,
evidence, source URLs, creator metadata, prior puzzles or other personas' data.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from ..schemas import NewsSnapshot, PuzzleCore, PuzzleWord
from .personas import Persona


class PlayerViewError(RuntimeError):
    """Raised when a view cannot be built from the puzzle/snapshot."""


def word_cells(word: PuzzleWord) -> list[tuple[int, int]]:
    """Return the 0-based (row, col) cells of a word, derived from position/direction/length."""
    dr, dc = (0, 1) if word.direction == "across" else (1, 0)
    r0, c0 = word.row - 1, word.col - 1
    return [(r0 + dr * i, c0 + dc * i) for i in range(len(word.answer))]


def revealed_pattern(word: PuzzleWord, solved_words: list[PuzzleWord], grid: list[str]) -> str:
    """Letters contributed by already-solved words at this word's crossing cells; '_' elsewhere."""
    solved_cells: set[tuple[int, int]] = set()
    for solved in solved_words:
        solved_cells.update(word_cells(solved))
    chars: list[str] = []
    for r, c in word_cells(word):
        if (r, c) in solved_cells:
            chars.append(grid[r][c])
        else:
            chars.append("_")
    return "".join(chars)


def build_turn_view(
    puzzle: PuzzleCore,
    snapshot: NewsSnapshot,
    persona: Persona,
    solved_ids: set[str],
    attempted_ids: set[str],
    streak: int,
) -> dict[str, Any]:
    """Build one turn's sanitised view for a persona."""
    if snapshot.news_date != puzzle.news_date:
        raise PlayerViewError(
            f"snapshot news_date ({snapshot.news_date}) does not match puzzle news_date ({puzzle.news_date})"
        )
    by_url = {article.url: article for article in snapshot.articles}
    words_by_id = {word.id: word for word in puzzle.words}
    unknown_solved = solved_ids - set(words_by_id)
    unknown_attempted = attempted_ids - set(words_by_id)
    if unknown_solved or unknown_attempted:
        raise PlayerViewError(
            f"unknown word ids in game state: solved={sorted(unknown_solved)}, attempted={sorted(unknown_attempted)}"
        )
    solved_words = [words_by_id[wid] for wid in sorted(solved_ids)]

    remaining: list[dict[str, Any]] = []
    for word in puzzle.words:
        if word.id in attempted_ids:
            continue
        article = by_url.get(word.source.url)
        if article is None:
            raise PlayerViewError(
                f"source article for {word.id} is missing from snapshot {snapshot.news_date}"
            )
        full_read = word.topic == persona.specialty
        remaining.append(
            {
                "id": word.id,
                "clue": word.clue,
                "length": len(word.answer),
                "source_headline": article.title,
                "source_body": article.body_text if full_read else None,
                "pattern": revealed_pattern(word, solved_words, puzzle.grid),
            }
        )
    return {
        "persona": persona.name,
        "misses_so_far": streak,
        "miss_limit": persona.miss_limit,
        "remaining": remaining,
    }


def view_hash(view: dict[str, Any]) -> str:
    """Stable hash of a turn view for traces/audits (not a security boundary)."""
    payload = json.dumps(view, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
