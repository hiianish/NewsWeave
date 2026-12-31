"""Deterministic 9x9 crossword layout solver for exactly 8 words.

Constraints enforced (same as the official checker):
- each word is placed once, straight, across or down;
- all open cells belong to placed words and form one orthogonally connected component;
- the grid's derived maximal runs match the 8 placed words exactly (no unintended runs);
- row-major numbering and 1-based starts are derived from the final grid.

Search notes:
- The first (longest) word is anchored horizontally at (0, 0) in an unbounded coordinate
  space; translation and 90-degree rotation invariance make this complete for any layout
  that fits a 9x9 box. Other words are placed whole, each crossing at least one existing
  letter. The final grid is normalised to the top-left and validated with ``derive_runs``.
- Deterministic: search order, candidate order and the node budget are deterministic.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from ..validation.rules import derive_runs
from .models import LayoutError, LayoutPlacement, LayoutSolution

GRID_SIZE = 9
_WORD_RE = re.compile(r"^[A-Z]{3,9}$")
_DIRECTIONS = (("across", 0, 1), ("down", 1, 0))
_DELTA = {"across": (0, 1), "down": (1, 0)}


@dataclass(frozen=True)
class _Placed:
    answer: str
    start: tuple[int, int]
    direction: str
    cells: tuple[tuple[int, int], ...]


class _StopSearch(Exception):
    pass


def _place_cells(word: str, r: int, c: int, dr: int, dc: int) -> tuple[tuple[int, int], ...]:
    return tuple((r + dr * i, c + dc * i) for i in range(len(word)))


def _normalise(cells: dict[tuple[int, int], str]) -> tuple[list[str], int, int] | None:
    if not cells:
        return None
    min_r = min(r for r, _ in cells)
    max_r = max(r for r, _ in cells)
    min_c = min(c for _, c in cells)
    max_c = max(c for _, c in cells)
    if max_r - min_r + 1 > GRID_SIZE or max_c - min_c + 1 > GRID_SIZE:
        return None
    rows = [["#"] * GRID_SIZE for _ in range(GRID_SIZE)]
    for (r, c), ch in cells.items():
        rows[r - min_r][c - min_c] = ch
    return ["".join(row) for row in rows], min_r, min_c


def _span_fits(cells: dict[tuple[int, int], str], new_cells: Iterable[tuple[int, int]]) -> bool:
    rows = [r for r, _ in cells]
    cols = [c for _, c in cells]
    rows.extend(r for r, _ in new_cells)
    cols.extend(c for _, c in new_cells)
    return (max(rows) - min(rows) + 1 <= GRID_SIZE) and (max(cols) - min(cols) + 1 <= GRID_SIZE)


def solve_layout(words: Sequence[str], *, max_nodes: int = 250_000) -> LayoutSolution | None:
    """Arrange exactly 8 unique words into a valid 9x9 crossword layout, or return None."""
    answers: list[str] = []
    for raw in words:
        answer = str(raw).strip().upper()
        if not _WORD_RE.fullmatch(answer):
            raise LayoutError(f"invalid word for layout: {raw!r}; expected 3-9 letters A-Z")
        answers.append(answer)
    if len(answers) != 8:
        raise LayoutError(f"need exactly 8 words for layout, got {len(answers)}")
    if len(set(answers)) != 8:
        raise LayoutError("words for layout must be unique")

    # Longest first; deterministic tie-break.
    ordered = sorted(answers, key=lambda w: (-len(w), w))
    first = ordered[0]

    cells: dict[tuple[int, int], str] = {}
    owners: dict[tuple[int, int, str], str] = {}
    placed: dict[str, _Placed] = {}
    failed_states: set[tuple] = set()
    solution: LayoutSolution | None = None
    nodes = 0

    def apply(word: str, direction: str, cs: tuple[tuple[int, int], ...]) -> tuple[list[tuple[int, int]], list[tuple[int, int, str]]]:
        added_cells: list[tuple[int, int]] = []
        added_owners: list[tuple[int, int, str]] = []
        for ch, cell in zip(word, cs):
            if cell not in cells:
                cells[cell] = ch
                added_cells.append(cell)
            owners[(cell[0], cell[1], direction)] = word
            added_owners.append((cell[0], cell[1], direction))
        placed[word] = _Placed(word, cs[0], direction, cs)
        return added_cells, added_owners

    def undo(word: str, added_cells: list[tuple[int, int]], added_owners: list[tuple[int, int, str]]) -> None:
        for key in added_owners:
            owners.pop(key, None)
        for cell in added_cells:
            cells.pop(cell, None)
        placed.pop(word, None)

    def candidates_for(word: str) -> list[tuple[str, tuple[tuple[int, int], ...]]]:
        found: dict[tuple[str, tuple[tuple[int, int], ...]], None] = {}
        for (r, c), ch in sorted(cells.items()):
            for index, letter in enumerate(word):
                if letter != ch:
                    continue
                for direction, dr, dc in _DIRECTIONS:
                    if (r, c, direction) in owners:
                        continue
                    cs = _place_cells(word, r - dr * index, c - dc * index, dr, dc)
                    key = (direction, cs)
                    if key in found:
                        continue
                    ok = True
                    for k, cell in enumerate(cs):
                        existing = cells.get(cell)
                        if existing is not None and (
                            existing != word[k] or (cell[0], cell[1], direction) in owners
                        ):
                            ok = False
                            break
                    if ok:
                        found[key] = None
        return sorted(
            found,
            key=lambda item: (
                -sum(1 for cell in item[1] if cell in cells),
                min(r for r, _ in item[1]),
                min(c for _, c in item[1]),
                item[0],
                item[1],
            ),
        )

    def maximal_run(cell: tuple[int, int], direction: str) -> tuple[tuple[int, int], ...]:
        dr, dc = _DELTA[direction]
        r, c = cell
        while (r - dr, c - dc) in cells:
            r, c = r - dr, c - dc
        run: list[tuple[int, int]] = []
        while (r, c) in cells:
            run.append((r, c))
            r, c = r + dr, c + dc
        return tuple(run)

    def future_can_cover(
        run_cells: tuple[tuple[int, int], ...], direction: str, unplaced_words: tuple[str, ...]
    ) -> bool:
        """Necessary condition: some unplaced word must be placeable over this unowned run."""
        text = "".join(cells[cell] for cell in run_cells)
        dr, dc = _DELTA[direction]
        length = len(run_cells)
        start_r, start_c = run_cells[0]
        for word in unplaced_words:
            if len(word) < length:
                continue
            for offset in range(len(word) - length + 1):
                if word[offset : offset + length] != text:
                    continue
                r0 = start_r - dr * offset
                c0 = start_c - dc * offset
                feasible = True
                for j, letter in enumerate(word):
                    cell = (r0 + dr * j, c0 + dc * j)
                    existing = cells.get(cell)
                    if existing is not None and (
                        existing != letter or (cell[0], cell[1], direction) in owners
                    ):
                        feasible = False
                        break
                if feasible:
                    return True
        return False

    def partial_state_ok(
        word_cells: tuple[tuple[int, int], ...], remaining: tuple[str, ...]
    ) -> bool:
        """Incremental pruning: every run touching the new word must still be completable."""
        checked: set[tuple[str, tuple[tuple[int, int], ...]]] = set()
        for cell in word_cells:
            for direction in ("across", "down"):
                run = maximal_run(cell, direction)
                if len(run) < 2:
                    continue
                key = (direction, run)
                if key in checked:
                    continue
                checked.add(key)
                owner_words = {
                    owners[(rr, cc, direction)]
                    for rr, cc in run
                    if (rr, cc, direction) in owners
                }
                if owner_words:
                    if len(owner_words) == 1:
                        owner = next(iter(owner_words))
                        if placed[owner].cells == run and placed[owner].direction == direction:
                            continue
                    return False
                if not future_can_cover(run, direction, remaining):
                    return False
        return True

    def finalize() -> LayoutSolution | None:
        normalised = _normalise(cells)
        if normalised is None:
            return None
        grid, min_r, min_c = normalised
        derived = derive_runs(grid)
        if len(derived) != len(answers):
            return None
        expected: set[tuple[str, int, int, str]] = set()
        for word, pl in placed.items():
            start_r, start_c = pl.start
            expected.add((pl.direction, start_r - min_r + 1, start_c - min_c + 1, word))
        if set(derived.values()) != expected:
            return None
        placements = [
            LayoutPlacement(id=run_id, direction=d, row=r, col=c, answer=word)
            for run_id, (d, r, c, word) in sorted(
                derived.items(), key=lambda kv: (int(kv[0][:-1]), kv[0][-1])
            )
        ]
        return LayoutSolution(grid=grid, placements=placements)

    def state_key(remaining: tuple[str, ...]) -> tuple:
        return (
            remaining,
            tuple(sorted(cells.items())),
            tuple(sorted(owners.items())),
        )

    def dfs(remaining: tuple[str, ...]) -> bool:
        nonlocal nodes, solution
        if solution is not None:
            return True
        if not remaining:
            candidate = finalize()
            if candidate is not None:
                solution = candidate
                return True
            return False

        key = state_key(remaining)
        if key in failed_states:
            return False

        # Only words that can cross the current grid are candidates for the next placement.
        options: list[tuple[int, int, str, list[tuple[str, tuple[tuple[int, int], ...]]]]] = []
        for word in remaining:
            cands = candidates_for(word)
            if cands:
                options.append((len(cands), -len(word), word, cands))
        if not options:
            failed_states.add(key)
            return False

        # Most constrained first; deterministic tie-break by longer word then alphabetical.
        options.sort(key=lambda item: (item[0], item[1], item[2]))

        for _count, _neg_len, word, cands in options:
            rest = tuple(w for w in remaining if w != word)
            for direction, cs in cands:
                nodes += 1
                if nodes > max_nodes:
                    raise _StopSearch()
                if not _span_fits(cells, cs):
                    continue
                added_cells, added_owners = apply(word, direction, cs)
                try:
                    if partial_state_ok(cs, rest) and dfs(rest):
                        return True
                finally:
                    undo(word, added_cells, added_owners)
        failed_states.add(key)
        return False

    # Anchor the first word horizontally at (0, 0).
    first_cells = _place_cells(first, 0, 0, 0, 1)
    apply(first, "across", first_cells)
    try:
        found = dfs(tuple(ordered[1:]))
    except _StopSearch:
        found = False
    finally:
        pass
    if not found or solution is None:
        return None
    return solution
