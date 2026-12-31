"""Format/rule mirror of the official ``check_puzzle.py``.

The official checker at the repository root is the contract. This module mirrors its logic
and messages so generation and tests get immediate, structured feedback without spawning a
subprocess for every attempt. Parity with the official checker is verified by
``tests/test_rules_parity.py``; accepted files are still re-checked with the official script.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

SIZE = 9
WORDS = 8
LIMIT = {"sports_fan": 3, "entertainment_fan": 4, "current_affairs_fan": 6}
TOPICS = {"sports", "entertainment", "current_affairs", "other"}


def derive_runs(grid: list[str]) -> dict[str, tuple[str, int, int, str]]:
    """Derive maximal across/down runs from a valid 9x9 grid, using the checker's numbering.

    Starting cells are numbered row-major; a cell that starts both an across and a down
    word increases the number once. Row/col are 1-based.
    """

    def at(r: int, c: int) -> str:
        return grid[r][c] if 0 <= r < SIZE and 0 <= c < SIZE else "#"

    runs: dict[str, tuple[str, int, int, str]] = {}
    n = 0
    for r in range(SIZE):
        for c in range(SIZE):
            if at(r, c) == "#":
                continue
            starts = []
            for direction, dr, dc in (("across", 0, 1), ("down", 1, 0)):
                if at(r - dr, c - dc) == "#" and at(r + dr, c + dc) != "#":
                    word, y, x = "", r, c
                    while at(y, x) != "#":
                        word += at(y, x)
                        y += dr
                        x += dc
                    starts.append((direction, word))
            if starts:
                n += 1
                for direction, word in starts:
                    runs[f"{n}{direction[0].upper()}"] = (direction, r + 1, c + 1, word)
    return runs


def check_puzzle_dict(p: dict[str, Any]) -> list[str]:
    """Mirror of ``check_puzzle.check`` — same rules, same error messages.

    May raise ``KeyError``/``TypeError``/``ValueError``/``AttributeError`` on malformed
    structures, exactly like the official function. Use ``check_puzzle_safe`` to capture
    those as a ``bad format`` error the way the official CLI does.
    """
    e: list[str] = []
    g = p["grid"]
    if len(g) != SIZE or any(len(r) != SIZE or not re.fullmatch(r"[A-Z#]+", r) for r in g):
        return ["grid must be 9 strings of 9 characters, A-Z or #"]

    runs = derive_runs(g)
    words = {w["id"]: w for w in p["words"]}
    if len(p["words"]) != WORDS or len(words) != WORDS:
        e.append(f"need exactly {WORDS} words with unique ids")
    if len({w["answer"] for w in p["words"]}) != len(p["words"]):
        e.append("duplicate answer")
    listed = {k: (w["direction"], w["row"], w["col"], w["answer"]) for k, w in words.items()}
    for k in runs.keys() | listed.keys():
        if runs.get(k) != listed.get(k):
            e.append(f"{k}: grid has {runs.get(k)}, words has {listed.get(k)}")

    cells = {(r, c) for r in range(SIZE) for c in range(SIZE) if g[r][c] != "#"}
    seen, todo = set(), list(cells)[:1]
    while todo:
        r, c = todo.pop()
        if (r, c) in seen or (r, c) not in cells:
            continue
        seen.add((r, c))
        todo += [(r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)]
    if seen != cells:
        e.append("words are not all connected")

    date.fromisoformat(p["news_date"])
    if not p["puzzle_id"]:
        e.append("puzzle_id is empty")

    for k, w in words.items():
        if len(w["answer"]) < 3:
            e.append(f"{k}: answer shorter than 3 letters")
        if w["topic"] not in TOPICS:
            e.append(f"{k}: unknown topic")
        if w["answer"].lower() in re.sub(r"[^a-z]", "", w["clue"].lower()):
            e.append(f"{k}: clue contains the answer")
        s = w["source"]
        if not s["url"].startswith("http"):
            e.append(f"{k}: bad source url")
        if s["published_date"] != p["news_date"]:
            e.append(f"{k}: source is not from news_date")

    if sorted(x["persona"] for x in p["plays"]) != sorted(LIMIT):
        e.append("need one play per persona")
    for x in p["plays"]:
        who, streak, solved = x["persona"], 0, set()
        if who not in LIMIT:
            continue
        for i, a in enumerate(x["attempts"]):
            if a["word"] not in words:
                e.append(f"{who}: unknown word {a['word']}")
                continue
            if streak >= LIMIT[who]:
                e.append(f"{who}: kept playing after giving up")
                break
            if a["guess"] == words[a["word"]]["answer"]:
                solved.add(a["word"])
                streak = 0
            else:
                streak += 1
        if x["gave_up"] != (streak >= LIMIT[who]):
            e.append(f"{who}: gave_up does not match attempts")
        if x["words_solved"] != len(solved):
            e.append(f"{who}: words_solved should be {len(solved)}")
    return e


def check_puzzle_safe(p: Any) -> list[str]:
    """Official-CLI equivalent: convert malformed structures into a single error string."""
    if not isinstance(p, dict):
        return [f"bad format: TypeError: expected object, got {type(p).__name__}"]
    try:
        return check_puzzle_dict(p)
    except (KeyError, TypeError, ValueError, AttributeError) as x:
        return [f"bad format: {type(x).__name__}: {x}"]


def check_core_dict(p: dict[str, Any]) -> list[str]:
    """Puzzle-only checks: same rules and messages as check_puzzle_dict, without plays.

    Used by the creator pipeline to validate a puzzle core before plays are attached.
    """
    e: list[str] = []
    g = p["grid"]
    if len(g) != SIZE or any(len(r) != SIZE or not re.fullmatch(r"[A-Z#]+", r) for r in g):
        return ["grid must be 9 strings of 9 characters, A-Z or #"]

    runs = derive_runs(g)
    words = {w["id"]: w for w in p["words"]}
    if len(p["words"]) != WORDS or len(words) != WORDS:
        e.append(f"need exactly {WORDS} words with unique ids")
    if len({w["answer"] for w in p["words"]}) != len(p["words"]):
        e.append("duplicate answer")
    listed = {k: (w["direction"], w["row"], w["col"], w["answer"]) for k, w in words.items()}
    for k in runs.keys() | listed.keys():
        if runs.get(k) != listed.get(k):
            e.append(f"{k}: grid has {runs.get(k)}, words has {listed.get(k)}")

    cells = {(r, c) for r in range(SIZE) for c in range(SIZE) if g[r][c] != "#"}
    seen, todo = set(), list(cells)[:1]
    while todo:
        r, c = todo.pop()
        if (r, c) in seen or (r, c) not in cells:
            continue
        seen.add((r, c))
        todo += [(r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)]
    if seen != cells:
        e.append("words are not all connected")

    date.fromisoformat(p["news_date"])
    if not p["puzzle_id"]:
        e.append("puzzle_id is empty")

    for k, w in words.items():
        if len(w["answer"]) < 3:
            e.append(f"{k}: answer shorter than 3 letters")
        if w["topic"] not in TOPICS:
            e.append(f"{k}: unknown topic")
        if w["answer"].lower() in re.sub(r"[^a-z]", "", w["clue"].lower()):
            e.append(f"{k}: clue contains the answer")
        s = w["source"]
        if not s["url"].startswith("http"):
            e.append(f"{k}: bad source url")
        if s["published_date"] != p["news_date"]:
            e.append(f"{k}: source is not from news_date")
    return e


def check_core_safe(p: Any) -> list[str]:
    if not isinstance(p, dict):
        return [f"bad format: TypeError: expected object, got {type(p).__name__}"]
    try:
        return check_core_dict(p)
    except (KeyError, TypeError, ValueError, AttributeError) as x:
        return [f"bad format: {type(x).__name__}: {x}"]
