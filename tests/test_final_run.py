from __future__ import annotations

import copy
import json
from pathlib import Path

import httpx
import pytest

from newsweave import orchestrator
from newsweave.config import load_config
from newsweave.creator.models import GenerationResult, InternalWordRecord, PlanSummary
from newsweave.llm import LLMClient
from newsweave.orchestrator import FinalRunError, run_final_and_report
from newsweave.player import PERSONA_ORDER, PlayBundle, TurnTrace, build_player_manifest
from newsweave.schemas import (
    PERSONA_LIMITS,
    CreatorState,
    MetaPatch,
    NewsSnapshot,
    PlayAttempt,
    PlayLog,
    Puzzle,
    PuzzleCore,
)
from newsweave.state import apply_patch, build_initial_state

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "configs" / "config.yaml")
FINAL_DATES = ["2026-12-29", "2026-12-31", "2027-01-01"]


def snapshots_for(dates: list[str], sample_snapshot: NewsSnapshot) -> dict[str, NewsSnapshot]:
    result: dict[str, NewsSnapshot] = {}
    for date in dates:
        snap = sample_snapshot.model_copy(deep=True)
        snap.news_date = date
        for article in snap.articles:
            article.published_date = date
            article.published_at = f"{date}T12:00:00Z"
        result[date] = snap
    return result


def core_for_date(
    sample_data: dict, date: str, puzzle_id: str
) -> tuple[PuzzleCore, list[InternalWordRecord]]:
    data = copy.deepcopy(sample_data)
    data["news_date"] = date
    data["puzzle_id"] = puzzle_id
    data.pop("plays", None)
    for word in data["words"]:
        word["source"]["published_date"] = date
    core = PuzzleCore.model_validate(data)
    records = [
        InternalWordRecord(
            id=w.id,
            direction=w.direction,
            row=w.row,
            col=w.col,
            answer=w.answer,
            clue=w.clue,
            topic=w.topic,
            source_title=w.source.title,
            source_url=w.source.url,
            published_date=w.source.published_date,
            article_id=f"fixture:{w.id}",
            planned_basis="headline",
            evidence_quote=w.source.title,
            in_headline=False,
            clue_attempts=1,
            judge_scores={"accuracy": 2, "fairness": 2, "nontriviality": 2, "clarity_interest": 2},
            slot_topic=w.topic,
            slot_basis="headline",
        )
        for w in core.words
    ]
    return core, records


def make_plays(core: PuzzleCore, solved_counts: tuple[int, int, int]):
    plays: list[PlayLog] = []
    traces: dict[str, list[TurnTrace]] = {}
    words = list(core.words)
    for persona, target in zip(PERSONA_ORDER, solved_counts, strict=True):
        limit = PERSONA_LIMITS[persona]
        attempts: list[PlayAttempt] = []
        streak = 0
        gave_up = False
        solved = 0
        persona_traces: list[TurnTrace] = []
        for index, word in enumerate(words):
            if index < target:
                guess, correct = word.answer, True
                solved += 1
                streak = 0
            else:
                guess, correct = "", False
                streak += 1
            attempts.append(PlayAttempt(word=word.id, guess=guess))
            persona_traces.append(
                TurnTrace(
                    word=word.id,
                    guess=guess,
                    confidence=80,
                    pattern_seen="_" * len(word.answer),
                    revealed_letters=0,
                    correct=correct,
                    streak_after=streak,
                    view_hash="h",
                )
            )
            if streak >= limit:
                gave_up = True
                break
        plays.append(PlayLog(persona=persona, attempts=attempts, gave_up=gave_up, words_solved=solved))
        traces[persona] = persona_traces
    return plays, traces


def state_at_version(label: str) -> CreatorState:
    manifest = build_player_manifest(CFG.llm.player)
    state = build_initial_state(
        player_manifest_hash=manifest.manifest_hash,
        date_plan_hash=CFG.dates.date_plan_hash(),
    )
    steps = 0 if label == "v0" else int(label[1:])
    for _ in range(steps):
        state, _ = apply_patch(
            state,
            MetaPatch(
                diagnosis="no change",
                hypothesis="",
                changes=[],
                expected_effect={},
            ),
        )
    return state


def fake_client() -> LLMClient:
    return LLMClient(
        api_key="test-key",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )


def test_final_run_writes_outputs_baseline_and_eval_report(sample_data, sample_snapshot, tmp_path, monkeypatch):
    snapshots = snapshots_for(FINAL_DATES, sample_snapshot)
    manifest = build_player_manifest(CFG.llm.player)
    sequences = {
        "final": [(5, 6, 5), (6, 5, 6), (5, 5, 6)],
        "baseline": [(8, 8, 8), (7, 8, 7), (8, 7, 8)],
    }
    counters = {"final": 0, "baseline": 0}
    gen_calls: list[dict] = []

    def fake_generate(news_date, snapshot, **kwargs):
        gen_calls.append({"news_date": news_date, "puzzle_id": kwargs["puzzle_id"], "seed": kwargs["seed"]})
        core, records = core_for_date(sample_data, news_date, kwargs["puzzle_id"])
        policy = kwargs["policy"]
        return GenerationResult(
            puzzle=core,
            internal_words=records,
            plan=PlanSummary(
                requested_topic=dict(policy.topic_target),
                requested_body_basis=dict(policy.body_basis_target),
                actual_topic=dict(policy.topic_target),
                actual_body_basis=dict(policy.body_basis_target),
                deviations=[],
            ),
            attempts=1,
            candidate_pool_size=9,
            seed=kwargs["seed"],
        )

    def fake_play(core, snapshot, *, client, llm_config, manifest):
        kind = "baseline" if core.puzzle_id.startswith("final") and counters["final"] >= 3 else "final"
        index = counters[kind]
        counters[kind] += 1
        plays, traces = make_plays(core, sequences[kind][index])
        full = Puzzle.model_validate(
            {**core.model_dump(mode="json"), "plays": [p.model_dump(mode="json") for p in plays]}
        )
        return PlayBundle(
            puzzle=full,
            plays=plays,
            traces=traces,
            player_manifest_hash=manifest.manifest_hash,
        )

    monkeypatch.setattr(orchestrator, "generate_puzzle", fake_generate)
    monkeypatch.setattr(orchestrator, "play_puzzle", fake_play)

    run_dir = tmp_path / "runs" / "release"
    output_dir = tmp_path / "output"
    report_dir = tmp_path / "reports"
    final_state = state_at_version("v5")
    baseline_state = state_at_version("v0")
    final_outcome, baseline_outcome = run_final_and_report(
        news_dates=FINAL_DATES,
        snapshot_provider=lambda d: snapshots[d],
        client=fake_client(),
        config=CFG,
        player_manifest=manifest,
        final_state=final_state,
        baseline_state=baseline_state,
        run_dir=run_dir,
        output_dir=output_dir,
        report_dir=report_dir,
    )

    assert final_outcome.state.label == "v5" and baseline_outcome.state.label == "v0"
    assert [p.puzzle_id for p in final_outcome.puzzles] == ["final-1", "final-2", "final-3"]
    assert [p.news_date for p in final_outcome.puzzles] == FINAL_DATES
    assert [p.metrics.reward for p in final_outcome.puzzles] == [3, 3, 3]
    assert [p.metrics.reward for p in baseline_outcome.puzzles] == [-6, -4, -5]
    assert [c["puzzle_id"] for c in gen_calls[:3]] == ["final-1", "final-2", "final-3"]
    assert [c["seed"] for c in gen_calls[:3]] == [1, 2, 3]

    for i, date in enumerate(FINAL_DATES, start=1):
        out = output_dir / f"final-{i}.json"
        assert out.is_file()
        data = json.loads(out.read_text(encoding="utf-8"))
        assert set(data) == {"puzzle_id", "news_date", "grid", "words", "plays"}
        assert data["puzzle_id"] == f"final-{i}"
        assert data["news_date"] == date
        assert len(data["words"]) == 8 and len(data["plays"]) == 3
        assert (run_dir / "final" / f"final-{i}" / "puzzle.json").is_file()
        assert (run_dir / "final" / f"final-{i}" / "draft.json").is_file()
        assert (run_dir / "final" / f"final-{i}" / "traces.json").is_file()
        assert (run_dir / "final" / f"final-{i}" / "diagnostics.json").is_file()
        assert (run_dir / "baseline" / f"final-{i}" / "puzzle.json").is_file()
        # baseline is evaluation-only and never promotes output files
        assert not (run_dir / "baseline" / f"final-{i}" / "output.json").exists()

    assert (report_dir / "checker_output.txt").is_file()
    eval_md = (report_dir / "eval_report.md").read_text(encoding="utf-8")
    assert "Held-out comparison" in eval_md
    assert "mean reward -5.00 -> 3.00 (+8.00)" in eval_md
    assert "in-band personas 0/9 -> 9/9" in eval_md
    eval_json = json.loads((report_dir / "eval_report.json").read_text(encoding="utf-8"))
    assert eval_json["final"]["aggregate"]["mean_reward"] == 3.0
    assert eval_json["baseline"]["aggregate"]["mean_reward"] == -5.0
    assert eval_json["final"]["player_manifest_hash"] == manifest.manifest_hash
    assert eval_json["baseline"]["player_manifest_hash"] == manifest.manifest_hash

    final_summary = json.loads((run_dir / "final" / "summary.json").read_text(encoding="utf-8"))
    assert final_summary["checker_passed"] is True
    assert final_summary["state_label"] == "v5"
    assert final_summary["dates"] == FINAL_DATES


def test_final_run_refuses_existing_outputs(tmp_path, sample_snapshot, monkeypatch):
    manifest = build_player_manifest(CFG.llm.player)
    output_dir = tmp_path / "output"
    output_dir.mkdir()
    (output_dir / "final-1.json").write_text("{}", encoding="utf-8")
    with pytest.raises(FinalRunError, match="output final files already exist"):
        run_final_and_report(
            news_dates=FINAL_DATES,
            snapshot_provider=lambda d: sample_snapshot,
            client=fake_client(),
            config=CFG,
            player_manifest=manifest,
            final_state=state_at_version("v5"),
            baseline_state=None,
            run_dir=tmp_path / "runs" / "release",
            output_dir=output_dir,
            report_dir=tmp_path / "reports",
        )


def test_final_run_rejects_wrong_immutable_block(tmp_path, sample_snapshot):
    manifest = build_player_manifest(CFG.llm.player)
    bad_state = build_initial_state(
        player_manifest_hash="f" * 64,
        date_plan_hash=CFG.dates.date_plan_hash(),
    )
    with pytest.raises(FinalRunError, match="immutable block"):
        run_final_and_report(
            news_dates=FINAL_DATES,
            snapshot_provider=lambda d: sample_snapshot,
            client=fake_client(),
            config=CFG,
            player_manifest=manifest,
            final_state=bad_state,
            baseline_state=None,
            run_dir=tmp_path / "runs" / "release",
            output_dir=tmp_path / "output",
            report_dir=tmp_path / "reports",
        )
