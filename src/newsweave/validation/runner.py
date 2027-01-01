"""Runs local mirror checks plus the unmodified official ``check_puzzle.py``."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..schemas import PERSONA_LIMITS, NewsSnapshot
from .rules import check_puzzle_safe

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CHECKER_PATH = _PROJECT_ROOT / "check_puzzle.py"


@dataclass
class OfficialCheckerResult:
    command: list[str]
    returncode: int
    passed: bool
    output: str


@dataclass
class FileValidationReport:
    path: Path
    errors: list[str] = field(default_factory=list)  # mirror + extra errors (not official)
    mirror_errors: list[str] = field(default_factory=list)
    extra_errors: list[str] = field(default_factory=list)
    official_passed: bool | None = None

    @property
    def passed(self) -> bool:
        if self.errors:
            return False
        return self.official_passed is not False


@dataclass
class ValidationOutcome:
    reports: list[FileValidationReport]
    official: OfficialCheckerResult | None = None

    @property
    def passed(self) -> bool:
        return all(r.passed for r in self.reports) and (self.official is None or self.official.passed)


def run_official_checker(
    paths: Sequence[Path], checker_path: Path | None = None,
) -> OfficialCheckerResult:
    """Invoke the untouched ``check_puzzle.py`` exactly as a reviewer would."""
    checker = Path(checker_path) if checker_path is not None else DEFAULT_CHECKER_PATH
    if not checker.is_file():
        raise FileNotFoundError(f"official checker not found: {checker}")
    file_args = [str(Path(p)) for p in paths]
    command = [sys.executable, str(checker), *file_args]
    proc = subprocess.run(
        command,
        cwd=str(checker.parent),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    output = (proc.stdout or "") + (proc.stderr or "")
    return OfficialCheckerResult(
        command=command, returncode=proc.returncode, passed=proc.returncode == 0, output=output
    )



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


def validate_puzzle_dict(
    puzzle: Any, *, snapshot: NewsSnapshot | None = None
) -> tuple[list[str], list[str]]:
    """Return (mirror_errors, extra_errors) for an in-memory puzzle object."""
    mirror_errors = check_puzzle_safe(puzzle)
    if mirror_errors:
        return mirror_errors, []
    try:
        extra_errors = extra_puzzle_checks(puzzle, snapshot=snapshot)
    except (KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
        # defensive: never crash validation on odd structures
        extra_errors = [f"extra-check error: {type(exc).__name__}: {exc}"]
    return mirror_errors, extra_errors


def validate_files(
    paths: Sequence[Path],
    *,
    run_official: bool = True,
    snapshot: NewsSnapshot | None = None,
    checker_path: Path | None = None,
) -> ValidationOutcome:
    """Validate files with mirror rules and the official checker."""
    file_paths = [Path(p) for p in paths]
    reports: list[FileValidationReport] = []
    for path in file_paths:
        report = FileValidationReport(path=path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            report.mirror_errors = [f"file not found: {path}"]
        except (OSError, ValueError) as exc:
            report.mirror_errors = [f"bad format: {type(exc).__name__}: {exc}"]
        else:
            report.mirror_errors, report.extra_errors = validate_puzzle_dict(data, snapshot=snapshot)
        report.errors = [*report.mirror_errors, *report.extra_errors]
        reports.append(report)

    official: OfficialCheckerResult | None = None
    if run_official and file_paths:
        outputs: list[str] = []
        all_passed = True
        command: list[str] = [sys.executable, str(checker_path or DEFAULT_CHECKER_PATH)]
        for report, path in zip(reports, file_paths):
            single = run_official_checker([path], checker_path=checker_path)
            report.official_passed = single.passed
            all_passed = all_passed and single.passed
            outputs.append(single.output.rstrip("\n"))
            command.extend(single.command[2:])
        official = OfficialCheckerResult(
            command=command,
            returncode=0 if all_passed else 1,
            passed=all_passed,
            output="\n".join(out for out in outputs if out),
        )
    return ValidationOutcome(reports=reports, official=official)
