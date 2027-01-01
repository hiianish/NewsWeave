from __future__ import annotations

import copy
import json
from itertools import pairwise
from pathlib import Path

import httpx
import pytest

from newsweave import orchestrator
from newsweave.config import load_config
from newsweave.creator.models import GenerationResult, InternalWordRecord, PlanSummary
from newsweave.llm import LLMClient
from newsweave.orchestrator import LoopError, run_loop
from newsweave.player import PERSONA_ORDER, PlayBundle, TurnTrace, build_player_manifest
from newsweave.schemas import (
    PERSONA_LIMITS,
    NewsSnapshot,
    PlayAttempt,
    PlayLog,
    Puzzle,
    PuzzleCore,
)
from newsweave.state import build_initial_state, load_state

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "configs" / "config.yaml")
LOOP_DATES = ["2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"]
SOLVED_SEQUENCE = [(7, 8, 7), (6, 7, 6), (5, 6, 5), (5, 5, 6), (5, 6, 5)]
EXPECTED_REWARDS = [-4, 1, 3, 3, 3]


def snapshots_for_loop(sample_snapshot: NewsSnapshot) -> dict[str, NewsSnapshot]:
    result: dict[str, NewsSnapshot] = {}
    for date in LOOP_DATES:
        snap = sample_snapshot.model_copy(deep=True)
        snap.news_date = date
        for article in snap.articles:
            article.published_date = date
            article.published_at = f"{date}T12:00:00Z"
        result[date] = snap
    return result


def core_for_date(sample_data: dict, date: str, puzzle_id: str) -> tuple[PuzzleCore, list[InternalWordRecord]]:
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
                guess = word.answer
                correct = True
                solved += 1
                streak = 0
            else:
                guess = ""
                correct = False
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
        plays.append(
            PlayLog(persona=persona, attempts=attempts, gave_up=gave_up, words_solved=solved)
        )
        traces[persona] = persona_traces
    return plays, traces


META_ROUND1_PATCH = {
    "diagnosis": "All three personas solved above the target band (too easy).",
    "hypothesis": "One other-topic word plus more body-basis entertainment clues should lower over-solves.",
    "changes": [
        {"op": "replace", "path": "/policy/topic_target/current_affairs", "value": 1},
        {"op": "replace", "path": "/policy/topic_target/other", "value": 1},
        {"op": "replace", "path": "/policy/body_basis_target/entertainment", "value": 2},
        {"op": "append", "path": "/lessons", "value": "Prefer body-only facts when everyone solves too many."},
    ],
    "expected_effect": {"sports_fan": "-1", "entertainment_fan": "-2", "current_affairs_fan": "-1"},
}


class FakeMetaTransport:
    def __init__(self):
        self.calls: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append(body)
        index = len(self.calls)
        if index == 1:
            patch = META_ROUND1_PATCH
        elif index == 2:
            # entertainment_fan is still out of band after round 2, so a no-op is rejected.
            patch = {
                "diagnosis": "entertainment_fan still solved 7/8; trim clue length.",
                "hypothesis": "Shorter clues are more oblique.",
                "changes": [
                    {"op": "replace", "path": "/policy/clue_style/max_words", "value": 15}
                ],
                "expected_effect": {"entertainment_fan": "-1"},
            }
        else:
            patch = {
                "diagnosis": f"Round {index}: all personas in band; no change.",
                "hypothesis": "",
                "changes": [],
                "expected_effect": {},
            }
        return httpx.Response(
            200,
            json={
                "model": "fake-deepseek",
                "choices": [{"message": {"role": "assistant", "content": json.dumps(patch)}}],
                "usage": {
                    "prompt_tokens": 300,
                    "completion_tokens": 60,
                    "total_tokens": 360,
                    "opencode": {"list_cost": 0.0003, "allowance": 0.0003, "billing_source": "go"},
                },
            },
        )


def test_run_loop_end_to_end_with_fake_generation_and_playback(sample_data, sample_snapshot, tmp_path, monkeypatch):
    snapshots = snapshots_for_loop(sample_snapshot)
    manifest = build_player_manifest(CFG.llm.player)
    meta_transport = FakeMetaTransport()
    client = LLMClient(
        api_key="test-key",
        transport=httpx.MockTransport(meta_transport.handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )

    gen_calls: list[dict] = []
    play_calls: list[int] = []

    def fake_generate(news_date, snapshot, **kwargs):
        gen_calls.append(
            {
                "news_date": news_date,
                "policy": kwargs["policy"],
                "guidance": kwargs["guidance"],
                "lessons": kwargs["lessons"],
                "recent_answers": set(kwargs.get("recent_answers") or set()),
                "puzzle_id": kwargs["puzzle_id"],
            }
        )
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
        round_index = len(play_calls)
        play_calls.append(round_index + 1)
        plays, traces = make_plays(core, SOLVED_SEQUENCE[round_index])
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
    seen_rounds: list[int] = []
    outcome = run_loop(
        LOOP_DATES,
        snapshot_provider=lambda d: snapshots[d],
        client=client,
        config=CFG,
        player_manifest=manifest,
        run_dir=run_dir,
        progress=lambda o: seen_rounds.append(o.round_no),
    )
    client.close()

    assert seen_rounds == [1, 2, 3, 4, 5]
    assert len(outcome.rounds) == 5
    assert [r.metrics.reward for r in outcome.rounds] == EXPECTED_REWARDS
    assert [r.metrics.band_hits for r in outcome.rounds] == [0, 2, 3, 3, 3]
    assert [r.metrics.solved["sports_fan"] for r in outcome.rounds] == [7, 6, 5, 5, 5]

    # States v0..v5 are chained and persist the round-1 meta patch.
    states = outcome.states
    assert [s.label for s in states] == ["v0", "v1", "v2", "v3", "v4", "v5"]
    for previous, current in pairwise(states):
        assert current.parent_hash == previous.hash
        assert current.version == previous.version + 1
        assert current.immutable == states[0].immutable
    final = outcome.final_state
    assert final is states[5]
    assert final.policy.topic_target == {"sports": 3, "entertainment": 3, "current_affairs": 1, "other": 1}
    assert final.policy.body_basis_target["entertainment"] == 2
    assert final.lessons == ["Prefer body-only facts when everyone solves too many."]
    assert states[0].policy.topic_target["other"] == 0
    assert final.policy.clue_style["max_words"] == 15

    # Round 2 used the updated state; every round's generation got previous answers as recent.
    assert gen_calls[0]["policy"].topic_target["other"] == 0
    assert gen_calls[1]["policy"].topic_target["other"] == 1
    assert gen_calls[1]["lessons"] == ["Prefer body-only facts when everyone solves too many."]
    sample_answers = {w["answer"] for w in sample_data["words"]}
    assert gen_calls[1]["recent_answers"] == sample_answers
    assert gen_calls[2]["recent_answers"] == sample_answers
    assert [c["puzzle_id"] for c in gen_calls] == [f"round-{i}" for i in range(1, 6)]

    # Meta role calls: 5, configured model + schema name.
    assert len(meta_transport.calls) == 5
    assert all(c["model"] == "deepseek-v4.1-flash" for c in meta_transport.calls)
    assert all(c["response_format"]["json_schema"]["name"] == "MetaPatch" for c in meta_transport.calls)

    # Round 1 applied four changes; round 2 changed max_words; rounds 3-5 were in-band no-ops.
    assert len(outcome.rounds[0].diffs) == 4
    assert [d["path"] for d in outcome.rounds[1].diffs] == ["policy.clue_style.max_words"]
    assert all(r.diffs == [] for r in outcome.rounds[2:])
    assert outcome.rounds[0].log_entry["changes"]

    # Artifacts: states, round directories, improvement log.
    for i, state in enumerate(states):
        assert load_state(run_dir / "state" / f"v{i}.json") == state
    for r in range(1, 6):
        round_dir = run_dir / "rounds" / f"round-{r}"
        for name in ("puzzle.json", "draft.json", "traces.json", "diagnostics.json", "patch.json", "record.json"):
            assert (round_dir / name).is_file(), name
        record = json.loads((round_dir / "record.json").read_text(encoding="utf-8"))
        assert record["round"] == r
        assert record["player_manifest_hash"] == manifest.manifest_hash

    # Diagnostics history grows, and metrics/diagnostics agree.
    diag2 = json.loads((run_dir / "rounds" / "round-2" / "diagnostics.json").read_text(encoding="utf-8"))
    assert diag2["diagnostics"]["round"] == 2
    assert len(diag2["diagnostics"]["history"]) == 1
    assert diag2["diagnostics"]["history"][0]["reward"] == -4
    assert diag2["diagnostics"]["reward"] == 1

    log_md = (run_dir / "improvement_log.md").read_text(encoding="utf-8")
    assert "## Round 1" in log_md and "## Round 5" in log_md
    assert "| 1 | 2026-12-24 | 7 / 8 / 7 | -4 | 0 | 4 | v0 -> v1 |" in log_md
    assert "`policy.topic_target.other`: 0 -> 1" in log_md
    assert "Prefer body-only facts when everyone solves too many." in log_md
    log_json = json.loads((run_dir / "improvement_log.json").read_text(encoding="utf-8"))
    assert len(log_json["entries"]) == 5
    assert [e["reward"] for e in log_json["entries"]] == EXPECTED_REWARDS

    summary = json.loads((run_dir / "loop_summary.json").read_text(encoding="utf-8"))
    assert summary["dates"] == LOOP_DATES
    assert summary["state_hashes"]["v5"] == final.hash


def test_run_loop_refuses_existing_run_directory(tmp_path, sample_snapshot, monkeypatch):
    run_dir = tmp_path / "runs" / "existing"
    (run_dir / "state").mkdir(parents=True)
    (run_dir / "state" / "v0.json").write_text("{}", encoding="utf-8")
    manifest = build_player_manifest(CFG.llm.player)
    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )
    with pytest.raises(LoopError, match="already contains loop state"):
        run_loop(
            LOOP_DATES,
            snapshot_provider=lambda d: sample_snapshot,
            client=client,
            config=CFG,
            player_manifest=manifest,
            run_dir=run_dir,
        )


def test_run_loop_rejects_start_state_with_wrong_immutable_block(tmp_path, sample_snapshot):
    manifest = build_player_manifest(CFG.llm.player)
    bad_state = build_initial_state(
        player_manifest_hash="f" * 64,
        date_plan_hash=CFG.dates.date_plan_hash(),
        validator_hash="e" * 64,
    )
    client = LLMClient(
        api_key="k",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )
    with pytest.raises(LoopError, match="immutable block"):
        run_loop(
            LOOP_DATES,
            snapshot_provider=lambda d: sample_snapshot,
            client=client,
            config=CFG,
            player_manifest=manifest,
            run_dir=tmp_path / "runs" / "bad",
            start_state=bad_state,
        )
