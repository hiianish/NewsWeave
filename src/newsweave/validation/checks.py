"""Stricter internal checks layered on top of the official checker rules."""

from __future__ import annotations

import re
from typing import Any

from ..schemas import PERSONA_LIMITS, NewsSnapshot


def extra_puzzle_checks(p: dict[str, Any], *, snapshot: NewsSnapshot | None = None) -> list[str]:
    """Checks the official checker does not perform.

    - plays: no duplicate attempts, attempts cover all 8 words unless the persona gave up,
      guesses are empty or uppercase A-Z, persona play entries are well formed.
    - clues: non-empty and whitespace-trimmed.
    - if a snapshot is supplied: each word's source URL exists in the snapshot and its answer
      appears as a whole token in the article's title or stored body text.
    """
    errors: list[str] = []
    words = {w["id"]: w for w in p.get("words", []) if isinstance(w, dict) and "id" in w}
    word_count = len(words)

    for w in words.values():
        clue = w.get("clue")
        if not isinstance(clue, str) or not clue.strip():
            errors.append(f"{w['id']}: clue is empty")

    for play in p.get("plays", []):
        if not isinstance(play, dict):
            errors.append("play entry is not an object")
            continue
        persona = play.get("persona")
        attempts = play.get("attempts", [])
        if not isinstance(attempts, list):
            errors.append(f"{persona}: attempts must be a list")
            continue
        seen: set[str] = set()
        for attempt in attempts:
            if not isinstance(attempt, dict):
                errors.append(f"{persona}: attempt is not an object")
                continue
            word_id = attempt.get("word")
            if word_id in seen:
                errors.append(f"{persona}: duplicate attempt for {word_id}")
            else:
                seen.add(word_id)
            guess = attempt.get("guess")
            if not isinstance(guess, str) or (guess != "" and not re.fullmatch(r"[A-Z]+", guess)):
                errors.append(f"{persona}: guess for {word_id} must be empty or uppercase A-Z")
        if word_count and len(attempts) > word_count:
            errors.append(f"{persona}: more attempts than words")
        gave_up = play.get("gave_up")
        if gave_up is False and word_count and len(attempts) != word_count:
            errors.append(f"{persona}: did not attempt all words and did not give up")
        if persona in PERSONA_LIMITS and gave_up is True and not attempts:
            errors.append(f"{persona}: gave_up without any attempts")

    if snapshot is not None:
        by_url = {a.url: a for a in snapshot.articles}
        for wid, w in words.items():
            source = w.get("source") if isinstance(w.get("source"), dict) else {}
            url = source.get("url")
            article = by_url.get(url)
            if article is None:
                errors.append(f"{wid}: source url is not in the news snapshot")
                continue
            if article.published_date != snapshot.news_date:
                errors.append(f"{wid}: snapshot article date mismatch")
            answer = str(w.get("answer", ""))
            text = f"{article.title}\n{article.body_text}"
            if answer and not re.search(rf"(?<![A-Za-z]){re.escape(answer)}(?![A-Za-z])", text, re.IGNORECASE):
                errors.append(f"{wid}: answer does not appear in its source article")
    return errors
