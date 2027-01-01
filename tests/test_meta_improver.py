from __future__ import annotations

import json
from pathlib import Path

import httpx

from newsweave.config import load_config
from newsweave.llm import LLMClient
from newsweave.player.simulator import TurnTrace
from newsweave.schemas import PlayAttempt, PlayLog, RoundMetrics
from newsweave.state import (
    build_diagnostics,
    build_initial_state,
    improve_state,
)

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "configs" / "config.yaml")

HASHES = {"player_manifest_hash": "a" * 64, "date_plan_hash": "b" * 64, "validator_hash": "c" * 64}


def meta_response(patch: dict, *, status: int = 200) -> httpx.Response:
    if status != 200:
        return httpx.Response(status, text="error")
    return httpx.Response(
        200,
        json={
            "model": "fake-deepseek",
            "choices": [{"message": {"role": "assistant", "content": json.dumps(patch)}}],
            "usage": {
                "prompt_tokens": 200,
                "completion_tokens": 80,
                "total_tokens": 280,
                "opencode": {"list_cost": 0.0002, "allowance": 0.0002, "billing_source": "go"},
            },
        },
    )


def make_client(responses: list[httpx.Response], captured: list[dict]) -> LLMClient:
    script = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        return script.pop(0) if len(script) > 1 else script[0]

    return LLMClient(
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )


VALID_PATCH = {
    "diagnosis": "All three personas solved above the 5-6 band (too easy).",
    "hypothesis": "Adding one other-topic word and raising the entertainment body-basis target should lower over-solves.",
    "changes": [
        {"op": "replace", "path": "/policy/topic_target/current_affairs", "value": 1},
        {"op": "replace", "path": "/policy/topic_target/other", "value": 1},
        {"op": "replace", "path": "/policy/body_basis_target/entertainment", "value": 2},
        {"op": "append", "path": "/lessons", "value": "Prefer body-only facts when everyone solves too many."},
    ],
    "expected_effect": {"sports_fan": "-1", "entertainment_fan": "-2", "current_affairs_fan": "-1"},
}


def test_improve_state_applies_valid_patch_and_uses_meta_role():
    state = build_initial_state(**HASHES)
    captured: list[dict] = []
    client = make_client([meta_response(VALID_PATCH)], captured)
    update = improve_state(
        state=state,
        client=client,
        role=CFG.llm.meta,
        diagnostics={"round": 1, "news_date": "2026-12-24", "reward": -4},
    )
    assert update.fallback_noop is False
    assert update.attempts == 1
    assert update.state.label == "v1"
    assert update.state.parent_hash == state.hash
    assert update.state.policy.topic_target["other"] == 1
    assert update.state.policy.body_basis_target["entertainment"] == 2
    assert update.state.lessons == ["Prefer body-only facts when everyone solves too many."]
    assert any(d["path"] == "policy.topic_target.other" for d in update.diffs)

    assert len(captured) == 1
    body = captured[0]
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["reasoning_effort"] == "high"
    assert body["temperature"] == 0.2
    assert body["response_format"]["json_schema"]["name"] == "MetaPatch"
    system_prompt = body["messages"][0]["content"]
    assert "reward" in system_prompt
    assert "other" in system_prompt
    user_prompt = body["messages"][1]["content"]
    assert "<diagnostics>" in user_prompt
    assert '"reward": -4' in user_prompt


def test_improve_state_retries_after_invalid_patch_with_feedback():
    state = build_initial_state(**HASHES)
    bad_patch = {
        "diagnosis": "bad",
        "hypothesis": "bad",
        "changes": [
            {"op": "replace", "path": "/policy/topic_target/sports", "value": 4},
            {"op": "replace", "path": "/policy/topic_target/other", "value": 1},
        ],
        "expected_effect": {},
    }
    captured: list[dict] = []
    client = make_client([meta_response(bad_patch), meta_response(VALID_PATCH)], captured)
    update = improve_state(
        state=state,
        client=client,
        role=CFG.llm.meta,
        diagnostics={"round": 1, "news_date": "2026-12-24", "reward": -4},
    )
    assert update.fallback_noop is False
    assert update.attempts == 2
    assert update.state.label == "v1"
    assert update.state.policy.topic_target["other"] == 1
    assert len(captured) == 2
    retry_messages = captured[1]["messages"]
    assert any(
        "previous patch was rejected" in m["content"] and "sum to 8" in m["content"]
        for m in retry_messages
        if m["role"] == "user"
    )


def test_improve_state_rejects_noop_patch_when_persona_out_of_band():
    state = build_initial_state(**HASHES)
    noop = {
        "diagnosis": "All personas too easy but no changes.",
        "hypothesis": "",
        "changes": [],
        "expected_effect": {},
    }
    captured: list[dict] = []
    client = make_client([meta_response(noop), meta_response(VALID_PATCH)], captured)
    update = improve_state(
        state=state,
        client=client,
        role=CFG.llm.meta,
        diagnostics={
            "round": 1,
            "news_date": "2026-12-24",
            "reward": -6,
            "personas": {"sports_fan": {"solved": 8, "in_band": False}},
        },
    )
    assert update.fallback_noop is False
    assert update.attempts == 2
    assert update.state.label == "v1"
    assert update.state.policy.topic_target["other"] == 1
    retry_text = "\n".join(m["content"] for m in captured[1]["messages"] if m["role"] == "user")
    assert "no-op patch rejected" in retry_text
    assert "sports_fan" in retry_text


def test_improve_state_rejects_same_value_patch_when_persona_out_of_band():
    state = build_initial_state(**HASHES)
    same_value = {
        "diagnosis": "claims a change but sets the current value.",
        "hypothesis": "",
        "changes": [
            {"op": "replace", "path": "/policy/clue_style/max_words", "value": 16}
        ],
        "expected_effect": {},
    }
    captured: list[dict] = []
    client = make_client([meta_response(same_value), meta_response(VALID_PATCH)], captured)
    update = improve_state(
        state=state,
        client=client,
        role=CFG.llm.meta,
        diagnostics={
            "round": 1,
            "news_date": "2026-12-24",
            "reward": -6,
            "personas": {"sports_fan": {"solved": 8, "in_band": False}},
        },
    )
    assert update.fallback_noop is False
    assert update.attempts == 2
    assert update.diffs
    retry_text = "\n".join(m["content"] for m in captured[1]["messages"] if m["role"] == "user")
    assert "changed no state values" in retry_text


def test_improve_state_allows_noop_when_every_persona_in_band():
    state = build_initial_state(**HASHES)
    noop = {
        "diagnosis": "All personas in band; keep policy.",
        "hypothesis": "",
        "changes": [],
        "expected_effect": {},
    }
    captured: list[dict] = []
    client = make_client([meta_response(noop)], captured)
    update = improve_state(
        state=state,
        client=client,
        role=CFG.llm.meta,
        diagnostics={
            "round": 2,
            "news_date": "2026-12-25",
            "reward": 3,
            "personas": {
                "sports_fan": {"solved": 5, "in_band": True},
                "entertainment_fan": {"solved": 6, "in_band": True},
                "current_affairs_fan": {"solved": 5, "in_band": True},
            },
        },
    )
    assert update.fallback_noop is False
    assert update.attempts == 1
    assert update.state.label == "v1"
    assert update.diffs == []
    assert len(captured) == 1


def test_improve_state_falls_back_to_logged_noop_after_repeated_invalid_patches(tmp_path):
    state = build_initial_state(**HASHES)
    bad_patch = {
        "diagnosis": "bad",
        "hypothesis": "bad",
        "changes": [{"op": "replace", "path": "/immutable/target_band", "value": [1, 8]}],
        "expected_effect": {},
    }
    captured: list[dict] = []
    client = make_client([meta_response(bad_patch)], captured)
    update = improve_state(
        state=state,
        client=client,
        role=CFG.llm.meta,
        diagnostics={"round": 1, "news_date": "2026-12-24"},
        max_attempts=2,
    )
    assert update.fallback_noop is True
    assert update.attempts == 2
    assert len(captured) == 2
    assert update.state.version == 1 and update.state.label == "v1"
    assert update.state.policy == state.policy
    assert update.state.guidance == state.guidance
    assert update.state.lessons == state.lessons
    assert update.diffs == []
    assert "could not produce a valid patch" in update.patch.diagnosis
    assert update.state.parent_hash == state.hash


def test_build_diagnostics_outcome_matrix():
    state = build_initial_state(**HASHES)
    plays = [
        PlayLog(
            persona="sports_fan",
            attempts=[PlayAttempt(word="3A", guess="ALBUM")],
            gave_up=False,
            words_solved=5,
        ),
        PlayLog(persona="entertainment_fan", attempts=[], gave_up=False, words_solved=6),
        PlayLog(persona="current_affairs_fan", attempts=[], gave_up=False, words_solved=5),
    ]
    traces = {
        "sports_fan": [
            TurnTrace(
                word="3A",
                guess="ALBUM",
                confidence=90,
                pattern_seen="_____",
                revealed_letters=0,
                correct=True,
                streak_after=0,
                view_hash="h",
            )
        ],
        "entertainment_fan": [],
        "current_affairs_fan": [],
    }
    internal_words = [
        {
            "id": "3A",
            "answer": "ALBUM",
            "topic": "entertainment",
            "planned_basis": "body",
            "in_headline": False,
            "clue": "Surprise midnight release with 11 new songs",
        }
    ]
    metrics = RoundMetrics(
        solved={"sports_fan": 5, "entertainment_fan": 6, "current_affairs_fan": 5},
        in_band={"sports_fan": True, "entertainment_fan": True, "current_affairs_fan": True},
        band_hits=3,
        band_excess=0,
        reward=3,
        unsupported_solves=1,
        reveal_assisted_solves=0,
    )
    diagnostics = build_diagnostics(
        round_no=2,
        news_date="2026-12-25",
        state=state,
        metrics=metrics,
        plays=plays,
        traces=traces,
        internal_words=internal_words,
        history=[{"round": 1, "reward": -4}],
    )
    assert diagnostics["round"] == 2
    assert diagnostics["reward"] == 3
    assert diagnostics["band_hits"] == 3
    assert diagnostics["unsupported_solves"] == 1
    assert diagnostics["reveal_assisted_solves"] == 0
    assert diagnostics["non_specialist_body_solves"] == 1
    assert diagnostics["answer_in_headline_words"] == 0
    assert diagnostics["personas"]["sports_fan"]["specialty"] == "sports"
    assert diagnostics["personas"]["sports_fan"]["solved"] == 5
    assert diagnostics["personas"]["sports_fan"]["attempts"] == 1
    assert diagnostics["personas"]["sports_fan"]["unsupported_solves"] == 1
    word = diagnostics["words"][0]
    assert word["id"] == "3A" and word["basis"] == "body"
    assert word["access"] == {"sports_fan": False, "entertainment_fan": True, "current_affairs_fan": False}
    assert word["outcomes"]["sports_fan"]["correct"] is True
    assert word["outcomes"]["sports_fan"]["revealed_letters"] == 0
    assert word["outcomes"]["entertainment_fan"] == {"attempted": False}
    assert diagnostics["history"] == [{"round": 1, "reward": -4}]
    assert set(diagnostics["current_state"]) == {"policy", "guidance", "lessons"}
    assert "immutable" not in json.dumps(diagnostics["current_state"])
