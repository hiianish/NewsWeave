"""Orchestration for the self-improvement loop, final run and baseline evaluation."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import ReleaseConfig, parse_iso_date
from .creator import GenerationResult, generate_puzzle
from .evaluation.metrics import compute_round_metrics, persona_excess
from .evaluation.reports import write_eval_report, write_improvement_log
from .llm import LLMClient
from .player import PlayBundle, play_puzzle
from .player.personas import PERSONA_ORDER
from .schemas import (
    CreatorState,
    MetaPatch,
    NewsSnapshot,
    OutcomeCell,
    RoundMetaSummary,
    RoundMetrics,
    RoundRecord,
    StateRef,
)
from .schemas.player import PlayerManifest
from .state import (
    StateIntegrityError,
    StateUpdate,
    build_diagnostics,
    build_immutable_block,
    build_initial_state,
    improve_state,
    save_state,
    validator_sha256,
    verify_state_hash,
)
from .validation.runner import validate_files


class LoopError(RuntimeError):
    """Raised when the self-improvement loop cannot complete cleanly."""


@dataclass
class RoundOutcome:
    round_no: int
    news_date: str
    puzzle_id: str
    state_before: CreatorState
    state_after: CreatorState
    generation: GenerationResult
    bundle: PlayBundle
    metrics: RoundMetrics
    diagnostics: dict[str, Any]
    meta_patch: MetaPatch
    diffs: list[dict[str, Any]]
    record: RoundRecord
    log_entry: dict[str, Any]
    fallback_noop: bool
    meta_attempts: int


@dataclass
class LoopOutcome:
    rounds: list[RoundOutcome]
    states: list[CreatorState]
    log_entries: list[dict[str, Any]]
    final_state: CreatorState
    run_dir: Path = field(default_factory=Path)


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf-8")


def _outcome_matrix(diagnostics: dict[str, Any]) -> list[OutcomeCell]:
    cells: list[OutcomeCell] = []
    for word in diagnostics["words"]:
        results: dict[str, str] = {}
        for persona in PERSONA_ORDER:
            outcome = word["outcomes"].get(persona, {"attempted": False})
            if not outcome.get("attempted"):
                results[persona] = "not_attempted"
            elif outcome.get("correct"):
                results[persona] = "correct"
            elif outcome.get("guess_kind") == "blank":
                results[persona] = "blank_miss"
            else:
                results[persona] = "wrong_miss"
        cells.append(
            OutcomeCell(
                word=word["id"],
                topic=word["topic"],
                basis=word["basis"],
                access=word["access"],
                results=results,
            )
        )
    return cells


def _log_entry(
    *,
    round_no: int,
    news_date: str,
    puzzle_id: str,
    state_before: CreatorState,
    state_after: CreatorState,
    player_manifest_hash: str,
    metrics: RoundMetrics,
    bundle: PlayBundle,
    update: StateUpdate,
    diagnostics: dict[str, Any],
) -> dict[str, Any]:
    persona_meta: dict[str, Any] = {}
    for name in PERSONA_ORDER:
        play = next((p for p in bundle.plays if p.persona == name), None)
        persona_meta[name] = {
            "attempts": len(play.attempts) if play is not None else 0,
            "gave_up": bool(play.gave_up) if play is not None else None,
            "unsupported_solves": diagnostics["personas"][name]["unsupported_solves"],
            "reveal_assisted_solves": diagnostics["personas"][name]["reveal_assisted_solves"],
        }
    return {
        "round": round_no,
        "news_date": news_date,
        "puzzle_id": puzzle_id,
        "player_manifest_hash": player_manifest_hash,
        "state_before": {"label": state_before.label, "hash": state_before.hash},
        "state_after": {"label": state_after.label, "hash": state_after.hash},
        "solved": dict(metrics.solved),
        "in_band": dict(metrics.in_band),
        "excess": {name: persona_excess(metrics.solved.get(name, 0)) for name in PERSONA_ORDER},
        "band_hits": metrics.band_hits,
        "band_excess": metrics.band_excess,
        "reward": metrics.reward,
        "unsupported_solves": metrics.unsupported_solves,
        "reveal_assisted_solves": metrics.reveal_assisted_solves,
        "personas": persona_meta,
        "diagnosis": update.patch.diagnosis,
        "hypothesis": update.patch.hypothesis,
        "expected_effect": dict(update.patch.expected_effect),
        "changes": update.diffs,
        "proposed_changes": [c.model_dump(mode="json") for c in update.patch.changes],
        "fallback_noop": update.fallback_noop,
        "meta_attempts": update.attempts,
    }


def run_loop(
    news_dates: list[str],
    *,
    snapshot_provider: Callable[[str], NewsSnapshot],
    client: LLMClient,
    config: ReleaseConfig,
    player_manifest: PlayerManifest,
    run_dir: str | Path,
    start_state: CreatorState | None = None,
    progress: Callable[[RoundOutcome], None] | None = None,
) -> LoopOutcome:
    """Run 5 sequential rounds: generate -> validate -> play -> metrics -> meta-improve."""
    dates = [parse_iso_date(d).isoformat() for d in news_dates]
    if len(dates) != 5 or len(set(dates)) != 5:
        raise LoopError("the improvement loop needs exactly 5 distinct news dates")

    run_path = Path(run_dir)
    state_dir = run_path / "state"
    rounds_dir = run_path / "rounds"
    if (state_dir / "v0.json").exists():
        raise LoopError(
            f"run directory already contains loop state: {state_dir / 'v0.json'}; use a fresh run id"
        )

    expected_immutable = build_immutable_block(
        player_manifest_hash=player_manifest.manifest_hash,
        date_plan_hash=config.dates.date_plan_hash(),
        validator_hash=validator_sha256(),
    )
    if start_state is None:
        state = build_initial_state(
            player_manifest_hash=player_manifest.manifest_hash,
            date_plan_hash=config.dates.date_plan_hash(),
            validator_hash=validator_sha256(),
        )
    else:
        verify_state_hash(start_state)
        if start_state.version != 0:
            raise LoopError("loop must start from creator state v0")
        if start_state.immutable != expected_immutable:
            raise LoopError(
                "start state immutable block does not match the frozen player/validator/date plan"
            )
        state = start_state
    save_state(state, state_dir / "v0.json")

    states: list[CreatorState] = [state]
    outcomes: list[RoundOutcome] = []
    entries: list[dict[str, Any]] = []
    recent_answers: set[str] = set()
    history: list[dict[str, Any]] = []

    for round_no, news_date in enumerate(dates, start=1):
        verify_state_hash(state)
        if state.immutable != expected_immutable:
            raise StateIntegrityError("immutable creator-state block changed during the loop")
        before = state
        snapshot = snapshot_provider(news_date)
        if snapshot.news_date != news_date:
            raise LoopError(
                f"snapshot date {snapshot.news_date} does not match loop date {news_date}"
            )

        puzzle_id = f"round-{round_no}"
        generation = generate_puzzle(
            news_date,
            snapshot,
            client=client,
            llm_config=config.llm,
            policy=before.policy,
            guidance=before.guidance,
            lessons=before.lessons,
            recent_answers=set(recent_answers),
            puzzle_id=puzzle_id,
            seed=round_no,
        )
        bundle = play_puzzle(
            generation.puzzle,
            snapshot,
            client=client,
            llm_config=config.llm,
            manifest=player_manifest,
        )

        round_dir = rounds_dir / f"round-{round_no}"
        round_dir.mkdir(parents=True, exist_ok=True)
        enforced_puzzle = bundle.to_spec_dict()
        puzzle_path = round_dir / "puzzle.json"
        _write_json(puzzle_path, enforced_puzzle)
        validation = validate_files([puzzle_path], run_official=True, snapshot=snapshot)
        if not validation.passed:
            details: list[str] = []
            for report in validation.reports:
                details.extend(report.errors)
            if validation.official is not None and not validation.official.passed:
                details.append(validation.official.output)
            raise LoopError(
                f"round {round_no} ({news_date}) failed validation: " + "; ".join(details)[:1500]
            )

        metrics = compute_round_metrics(
            bundle.plays, traces=bundle.traces, internal_words=generation.internal_words
        )
        diagnostics = build_diagnostics(
            round_no=round_no,
            news_date=news_date,
            state=before,
            metrics=metrics,
            plays=bundle.plays,
            traces=bundle.traces,
            internal_words=generation.internal_words,
            history=list(history),
        )
        update = improve_state(
            state=before,
            client=client,
            role=config.llm.meta,
            diagnostics=diagnostics,
        )
        after = update.state
        verify_state_hash(after)
        if after.immutable != expected_immutable:
            raise StateIntegrityError("meta-improver altered immutable creator-state fields")
        if after.parent_hash != before.hash or after.version != before.version + 1:
            raise StateIntegrityError("new creator state is not correctly chained to its parent")
        save_state(after, state_dir / f"v{after.version}.json")

        record = RoundRecord(
            round=round_no,
            news_date=news_date,
            puzzle_id=puzzle_id,
            state_before=StateRef(label=before.label, hash=before.hash or ""),
            state_after=StateRef(label=after.label, hash=after.hash or ""),
            player_manifest_hash=player_manifest.manifest_hash,
            metrics=metrics,
            outcome_matrix=_outcome_matrix(diagnostics),
            meta=RoundMetaSummary(
                diagnosis=update.patch.diagnosis,
                hypothesis=update.patch.hypothesis,
                changes=update.patch.changes,
                expected_effect=update.patch.expected_effect,
                applied=not update.fallback_noop,
                fallback_noop=update.fallback_noop,
                attempts=update.attempts,
            ),
        )
        entry = _log_entry(
            round_no=round_no,
            news_date=news_date,
            puzzle_id=puzzle_id,
            state_before=before,
            state_after=after,
            player_manifest_hash=player_manifest.manifest_hash,
            metrics=metrics,
            bundle=bundle,
            update=update,
            diagnostics=diagnostics,
        )

        # Round artifacts (all under gitignored runs/).
        _write_json(
            round_dir / "draft.json",
            {
                "state_label": before.label,
                "state_hash": before.hash,
                "puzzle": generation.puzzle.model_dump(mode="json"),
                "words_internal": generation.internal_word_dicts(),
                "plan": generation.plan.as_dict(),
                "attempts": generation.attempts,
                "candidate_pool_size": generation.candidate_pool_size,
                "seed": generation.seed,
            },
        )
        _write_json(round_dir / "traces.json", bundle.traces_dict())
        _write_json(
            round_dir / "diagnostics.json",
            {"diagnostics": diagnostics, "metrics": metrics.model_dump(mode="json")},
        )
        _write_json(
            round_dir / "patch.json",
            {
                "patch": update.patch.model_dump(mode="json"),
                "diffs": update.diffs,
                "fallback_noop": update.fallback_noop,
                "attempts": update.attempts,
            },
        )
        _write_json(round_dir / "record.json", record.model_dump(mode="json"))

        outcome = RoundOutcome(
            round_no=round_no,
            news_date=news_date,
            puzzle_id=puzzle_id,
            state_before=before,
            state_after=after,
            generation=generation,
            bundle=bundle,
            metrics=metrics,
            diagnostics=diagnostics,
            meta_patch=update.patch,
            diffs=update.diffs,
            record=record,
            log_entry=entry,
            fallback_noop=update.fallback_noop,
            meta_attempts=update.attempts,
        )
        outcomes.append(outcome)
        entries.append(entry)
        history.append(
            {
                "round": round_no,
                "news_date": news_date,
                "reward": metrics.reward,
                "band_hits": metrics.band_hits,
                "band_excess": metrics.band_excess,
                "solved": dict(metrics.solved),
                "changes": [
                    {"path": diff.get("path"), "old": diff.get("old"), "new": diff.get("new")}
                    for diff in update.diffs
                ],
                "diagnosis": update.patch.diagnosis[:300],
            }
        )
        recent_answers.update(str(word.answer) for word in generation.internal_words)
        states.append(after)
        state = after
        if progress is not None:
            progress(outcome)

    write_improvement_log(entries, run_dir=run_path)
    _write_json(
        run_path / "loop_summary.json",
        {
            "dates": dates,
            "player_manifest_hash": player_manifest.manifest_hash,
            "state_hashes": {s.label: s.hash for s in states},
            "rounds": [
                {
                    "round": o.round_no,
                    "news_date": o.news_date,
                    "puzzle_id": o.puzzle_id,
                    "solved": o.metrics.solved,
                    "reward": o.metrics.reward,
                    "band_hits": o.metrics.band_hits,
                    "band_excess": o.metrics.band_excess,
                    "state_before": o.state_before.label,
                    "state_after": o.state_after.label,
                }
                for o in outcomes
            ],
        },
    )
    return LoopOutcome(
        rounds=outcomes,
        states=states,
        log_entries=entries,
        final_state=state,
        run_dir=run_path,
    )


class FinalRunError(RuntimeError):
    """Raised when the final run or baseline cannot complete cleanly."""


@dataclass
class FinalPuzzleOutcome:
    slot: int
    news_date: str
    puzzle_id: str
    state: CreatorState
    generation: GenerationResult
    bundle: PlayBundle
    metrics: Any
    diagnostics: dict[str, Any]
    paths: dict[str, Path] = field(default_factory=dict)

    def summary(self) -> dict[str, Any]:
        solved = self.metrics.solved
        return {
            "slot": self.slot,
            "puzzle_id": self.puzzle_id,
            "news_date": self.news_date,
            "state_label": self.state.label,
            "state_hash": self.state.hash,
            "solved": dict(solved),
            "in_band": dict(self.metrics.in_band),
            "band_hits": self.metrics.band_hits,
            "band_excess": self.metrics.band_excess,
            "reward": self.metrics.reward,
            "unsupported_solves": self.metrics.unsupported_solves,
            "reveal_assisted_solves": self.metrics.reveal_assisted_solves,
            "plan": self.generation.plan.as_dict(),
            "attempts": self.generation.attempts,
            "candidate_pool_size": self.generation.candidate_pool_size,
            "judge_means": _judge_means(self.generation.internal_words),
        }


@dataclass
class FinalRunOutcome:
    kind: str
    state: CreatorState
    puzzles: list[FinalPuzzleOutcome]
    output_paths: list[Path] = field(default_factory=list)
    checker_output: str = ""
    summary_path: Path | None = None


def _judge_means(internal_words: list[Any]) -> dict[str, float]:
    keys = ("accuracy", "fairness", "nontriviality", "clarity_interest")
    totals = {key: 0.0 for key in keys}
    count = 0
    for word in internal_words:
        scores = getattr(word, "judge_scores", None) or {}
        if not scores:
            continue
        for key in keys:
            totals[key] += float(scores.get(key, 0) or 0)
        count += 1
    if not count:
        return {}
    return {key: round(total / count, 3) for key, total in totals.items()}


def _verify_state(state: CreatorState, config: ReleaseConfig, player_manifest: PlayerManifest) -> None:
    try:
        verify_state_hash(state)
    except StateIntegrityError as exc:
        raise FinalRunError(str(exc)) from exc
    expected = build_immutable_block(
        player_manifest_hash=player_manifest.manifest_hash,
        date_plan_hash=config.dates.date_plan_hash(),
        validator_hash=validator_sha256(),
    )
    if state.immutable != expected:
        raise FinalRunError(
            "creator state immutable block does not match the frozen player/validator/date plan"
        )


def _run_dates(
    *,
    kind: str,
    news_dates: list[str],
    snapshot_provider: Callable[[str], NewsSnapshot],
    client: LLMClient,
    config: ReleaseConfig,
    player_manifest: PlayerManifest,
    state: CreatorState,
    run_dir: Path,
    output_dir: Path | None,
    report_dir: Path | None,
    progress: Callable[[FinalPuzzleOutcome], None] | None,
) -> FinalRunOutcome:
    dates = [parse_iso_date(d).isoformat() for d in news_dates]
    if len(dates) != 3 or len(set(dates)) != 3:
        raise FinalRunError(f"the {kind} run needs exactly 3 distinct news dates")
    if dates != sorted(dates):
        raise FinalRunError(f"the {kind} dates must be in ascending order")

    _verify_state(state, config, player_manifest)

    set_dir = run_dir / kind
    if (set_dir / "final-1").exists():
        raise FinalRunError(f"{kind} run already exists at {set_dir}; use a fresh run id")
    if output_dir is not None:
        existing = [output_dir / f"final-{i}.json" for i in (1, 2, 3)]
        if any(path.exists() for path in existing):
            raise FinalRunError(
                f"output final files already exist in {output_dir}; remove them or use a fresh output dir"
            )

    outcomes: list[FinalPuzzleOutcome] = []
    recent_answers: set[str] = set()
    for slot, news_date in enumerate(dates, start=1):
        snapshot = snapshot_provider(news_date)
        if snapshot.news_date != news_date:
            raise FinalRunError(
                f"snapshot date {snapshot.news_date} does not match {kind} date {news_date}"
            )
        puzzle_id = f"final-{slot}"
        generation = generate_puzzle(
            news_date,
            snapshot,
            client=client,
            llm_config=config.llm,
            policy=state.policy,
            guidance=state.guidance,
            lessons=state.lessons,
            recent_answers=set(recent_answers),
            puzzle_id=puzzle_id,
            seed=slot,
        )
        bundle = play_puzzle(
            generation.puzzle,
            snapshot,
            client=client,
            llm_config=config.llm,
            manifest=player_manifest,
        )
        slot_dir = set_dir / puzzle_id
        slot_dir.mkdir(parents=True, exist_ok=True)
        puzzle_path = slot_dir / "puzzle.json"
        _write_json(puzzle_path, bundle.to_spec_dict())
        validation = validate_files([puzzle_path], run_official=True, snapshot=snapshot)
        if not validation.passed:
            details: list[str] = []
            for report in validation.reports:
                details.extend(report.errors)
            if validation.official is not None and not validation.official.passed:
                details.append(validation.official.output)
            raise FinalRunError(
                f"{kind} {puzzle_id} ({news_date}) failed validation: " + "; ".join(details)[:1500]
            )

        metrics = compute_round_metrics(
            bundle.plays, traces=bundle.traces, internal_words=generation.internal_words
        )
        diagnostics = build_diagnostics(
            round_no=slot,
            news_date=news_date,
            state=state,
            metrics=metrics,
            plays=bundle.plays,
            traces=bundle.traces,
            internal_words=generation.internal_words,
            history=[],
        )
        _write_json(
            slot_dir / "draft.json",
            {
                "state_label": state.label,
                "state_hash": state.hash,
                "puzzle": generation.puzzle.model_dump(mode="json"),
                "words_internal": generation.internal_word_dicts(),
                "plan": generation.plan.as_dict(),
                "attempts": generation.attempts,
                "candidate_pool_size": generation.candidate_pool_size,
                "seed": generation.seed,
            },
        )
        _write_json(slot_dir / "traces.json", bundle.traces_dict())
        _write_json(
            slot_dir / "diagnostics.json",
            {"diagnostics": diagnostics, "metrics": metrics.model_dump(mode="json")},
        )
        outcome = FinalPuzzleOutcome(
            slot=slot,
            news_date=news_date,
            puzzle_id=puzzle_id,
            state=state,
            generation=generation,
            bundle=bundle,
            metrics=metrics,
            diagnostics=diagnostics,
            paths={
                "slot_dir": slot_dir,
                "puzzle": puzzle_path,
                "draft": slot_dir / "draft.json",
                "traces": slot_dir / "traces.json",
                "diagnostics": slot_dir / "diagnostics.json",
            },
        )
        outcomes.append(outcome)
        recent_answers.update(str(word.answer) for word in generation.internal_words)
        if progress is not None:
            progress(outcome)

    output_paths: list[Path] = []
    checker_output = ""
    checker_passed: bool | None = None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        for outcome in outcomes:
            target = output_dir / f"{outcome.puzzle_id}.json"
            target.write_text(
                json.dumps(outcome.bundle.to_spec_dict(), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            outcome.paths["output"] = target
            output_paths.append(target)
        combined = validate_files(output_paths, run_official=True, snapshot=None)
        checker_output = combined.official.output if combined.official is not None else ""
        checker_passed = combined.passed
        if not combined.passed:
            raise FinalRunError(
                f"{kind} files failed the combined official checker run: {checker_output[:1500]}"
            )
        if report_dir is not None:
            report_dir.mkdir(parents=True, exist_ok=True)
            checker_path = report_dir / "checker_output.txt"
            checker_path.write_text(checker_output, encoding="utf-8")

    summary_path = set_dir / "summary.json"
    _write_json(
        summary_path,
        {
            "kind": kind,
            "state_label": state.label,
            "state_hash": state.hash,
            "player_manifest_hash": player_manifest.manifest_hash,
            "dates": dates,
            "puzzles": [o.summary() for o in outcomes],
            "outputs": [str(p) for p in output_paths],
            "checker_passed": checker_passed,
            "checker_output": checker_output,
        },
    )
    return FinalRunOutcome(
        kind=kind,
        state=state,
        puzzles=outcomes,
        output_paths=output_paths,
        checker_output=checker_output,
        summary_path=summary_path,
    )


def run_final(
    news_dates: list[str],
    *,
    snapshot_provider: Callable[[str], NewsSnapshot],
    client: LLMClient,
    config: ReleaseConfig,
    player_manifest: PlayerManifest,
    state: CreatorState,
    run_dir: str | Path,
    output_dir: str | Path = "output",
    report_dir: str | Path = "reports",
    progress: Callable[[FinalPuzzleOutcome], None] | None = None,
) -> FinalRunOutcome:
    """Run the final creator on the three unseen dates and promote final-1..3.json."""
    return _run_dates(
        kind="final",
        news_dates=news_dates,
        snapshot_provider=snapshot_provider,
        client=client,
        config=config,
        player_manifest=player_manifest,
        state=state,
        run_dir=Path(run_dir),
        output_dir=Path(output_dir),
        report_dir=Path(report_dir),
        progress=progress,
    )


def run_baseline(
    news_dates: list[str],
    *,
    snapshot_provider: Callable[[str], NewsSnapshot],
    client: LLMClient,
    config: ReleaseConfig,
    player_manifest: PlayerManifest,
    state: CreatorState,
    run_dir: str | Path,
    progress: Callable[[FinalPuzzleOutcome], None] | None = None,
) -> FinalRunOutcome:
    """Run the evaluation-only v0 baseline on the same final dates; never writes output/."""
    return _run_dates(
        kind="baseline",
        news_dates=news_dates,
        snapshot_provider=snapshot_provider,
        client=client,
        config=config,
        player_manifest=player_manifest,
        state=state,
        run_dir=Path(run_dir),
        output_dir=None,
        report_dir=None,
        progress=progress,
    )


def run_final_and_report(
    *,
    news_dates: list[str],
    snapshot_provider: Callable[[str], NewsSnapshot],
    client: LLMClient,
    config: ReleaseConfig,
    player_manifest: PlayerManifest,
    final_state: CreatorState,
    baseline_state: CreatorState | None,
    run_dir: str | Path,
    output_dir: str | Path = "output",
    report_dir: str | Path = "reports",
    progress: Callable[[str, FinalPuzzleOutcome], None] | None = None,
) -> tuple[FinalRunOutcome, FinalRunOutcome | None]:
    """Convenience wrapper: run final (and optionally baseline) then write eval_report."""
    run_path = Path(run_dir)
    final_outcome = _run_dates(
        kind="final",
        news_dates=news_dates,
        snapshot_provider=snapshot_provider,
        client=client,
        config=config,
        player_manifest=player_manifest,
        state=final_state,
        run_dir=run_path,
        output_dir=Path(output_dir),
        report_dir=Path(report_dir),
        progress=(lambda o: progress("final", o)) if progress else None,
    )
    baseline_outcome = None
    if baseline_state is not None:
        baseline_outcome = _run_dates(
            kind="baseline",
            news_dates=news_dates,
            snapshot_provider=snapshot_provider,
            client=client,
            config=config,
            player_manifest=player_manifest,
            state=baseline_state,
            run_dir=run_path,
            output_dir=None,
            report_dir=None,
            progress=(lambda o: progress("baseline", o)) if progress else None,
        )
    write_eval_report(
        final_outcome,
        baseline_outcome,
        report_dir=Path(report_dir),
    )
    return final_outcome, baseline_outcome

