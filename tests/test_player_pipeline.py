from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest

from newsweave.config import load_config
from newsweave.llm import LLMClient
from newsweave.player import (
    PlayerChoiceError,
    PlayerManifestError,
    build_player_manifest,
    build_player_messages,
    build_turn_view,
    get_persona,
    play_puzzle,
)
from newsweave.schemas import PuzzleCore
from newsweave.validation.rules import check_puzzle_dict
from newsweave.validation.runner import run_official_checker

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "configs" / "release.yaml")


def extract_block(text: str, tag: str) -> dict:
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", text, flags=re.DOTALL)
    assert match, f"missing <{tag}> block"
    return json.loads(match.group(1))


class ScriptedPlayer:
    """Fake OpenCode Go transport that answers player turns as a scripted solver."""

    def __init__(self, answers: dict[str, str], *, mode: str = "solve_all"):
        self.answers = answers
        self.mode = mode
        self.calls: list[dict] = []
        self.sessions: list[str] = []
        self.views: list[dict] = []

    def _response(self, payload: dict) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "fake-claude",
                "choices": [{"message": {"role": "assistant", "content": json.dumps(payload)}}],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                    "opencode": {"list_cost": 0.0001, "allowance": 0.0001, "billing_source": "go"},
                },
            },
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.calls.append(body)
        self.sessions.append(request.headers.get("x-opencode-session", ""))
        rf = body.get("response_format") or {}
        assert (rf.get("json_schema") or {}).get("name") == "PlayerChoice"
        messages = body["messages"]
        turn_message = next(m["content"] for m in messages if "<turn>" in m["content"])
        view = extract_block(turn_message, "turn")
        self.views.append(view)
        remaining = view["remaining"]

        if self.mode == "always_invalid":
            return self._response({"word": "NOPE", "guess": "", "confidence": 0})
        if self.mode == "invalid_once" and len(self.calls) == 1:
            return self._response({"word": "NOPE", "guess": "", "confidence": 0})

        item = remaining[0]
        return self._response(
            {"word": item["id"], "guess": self.answers[item["id"]], "confidence": 95}
        )


def make_client(script: ScriptedPlayer) -> LLMClient:
    return LLMClient(
        api_key="test-key",
        transport=httpx.MockTransport(script.handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )


def core_from_sample(sample_data) -> PuzzleCore:
    return PuzzleCore.model_validate({k: v for k, v in sample_data.items() if k != "plays"})


def test_play_puzzle_attaches_checker_valid_plays(sample_data, sample_snapshot, tmp_path):
    core = core_from_sample(sample_data)
    answers = {w.id: w.answer for w in core.words}
    topics = {w.id: w.topic for w in core.words}
    script = ScriptedPlayer(answers)
    client = make_client(script)
    manifest = build_player_manifest(CFG.llm.player)
    try:
        bundle = play_puzzle(
            core, sample_snapshot, client=client, llm_config=CFG.llm, manifest=manifest
        )
    finally:
        client.close()

    assert len(bundle.plays) == 3
    assert bundle.player_manifest_hash == manifest.manifest_hash
    for play in bundle.plays:
        assert play.words_solved == 8
        assert play.gave_up is False
        assert len(play.attempts) == 8
        assert all(attempt.guess == answers[attempt.word] for attempt in play.attempts)

    spec = bundle.to_spec_dict()
    assert set(spec) == {"puzzle_id", "news_date", "grid", "words", "plays"}
    assert check_puzzle_dict(spec) == []
    path = tmp_path / "played.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    official = run_official_checker([path])
    assert official.passed, official.output

    # 3 personas x 8 solved turns = 24 calls, all on the frozen player model.
    assert len(script.calls) == 24
    assert all(body["model"] == "claude-haiku-5-5" for body in script.calls)
    assert all("temperature" not in body for body in script.calls)

    # 3 stable session ids, one per persona, 8 calls each.
    counts: dict[str, int] = {}
    for sid in script.sessions:
        counts[sid] = counts.get(sid, 0) + 1
    assert len(counts) == 3 and set(counts.values()) == {8}

    # Views respect reading access: body only on the persona's specialty topic.
    specialty = {"sports_fan": "sports", "entertainment_fan": "entertainment", "current_affairs_fan": "current_affairs"}
    for view in script.views:
        persona = view["persona"]
        for item in view["remaining"]:
            assert set(item) == {"id", "clue", "length", "source_headline", "source_body", "pattern"}
            if topics[item["id"]] == specialty[persona]:
                assert item["source_body"] is not None
            else:
                assert item["source_body"] is None
        serialized = json.dumps(view)
        assert '"answer"' not in serialized
        assert '"topic"' not in serialized
        assert '"basis"' not in serialized

    # Trace has one entry per call and records the pattern seen.
    for persona, traces in bundle.traces.items():
        assert len(traces) == 8
        assert all(len(t.pattern_seen) >= 3 for t in traces)


def test_invalid_word_choice_is_retried_with_feedback(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    answers = {w.id: w.answer for w in core.words}
    script = ScriptedPlayer(answers, mode="invalid_once")
    client = make_client(script)
    manifest = build_player_manifest(CFG.llm.player)
    try:
        bundle = play_puzzle(
            core, sample_snapshot, client=client, llm_config=CFG.llm, manifest=manifest
        )
    finally:
        client.close()

    assert len(script.calls) == 25  # one rejected choice + the normal 24
    second_call = script.calls[1]
    assert any(
        m["role"] == "user" and "previous choice was invalid" in m["content"]
        for m in second_call["messages"]
    )
    assert all(play.words_solved == 8 for play in bundle.plays)


def test_always_invalid_choice_fails_after_bounded_retries(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    answers = {w.id: w.answer for w in core.words}
    script = ScriptedPlayer(answers, mode="always_invalid")
    client = make_client(script)
    manifest = build_player_manifest(CFG.llm.player)
    try:
        with pytest.raises(PlayerChoiceError):
            play_puzzle(
                core, sample_snapshot, client=client, llm_config=CFG.llm, manifest=manifest
            )
    finally:
        client.close()
    assert len(script.calls) == 3  # MAX_CHOICE_ATTEMPTS bound


def test_manifest_mismatch_stops_before_any_llm_call(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    answers = {w.id: w.answer for w in core.words}
    script = ScriptedPlayer(answers)
    client = make_client(script)
    wrong_manifest = build_player_manifest(CFG.llm.creator)  # frozen for the wrong model
    try:
        with pytest.raises(PlayerManifestError):
            play_puzzle(
                core,
                sample_snapshot,
                client=client,
                llm_config=CFG.llm,
                manifest=wrong_manifest,
            )
    finally:
        client.close()
    assert script.calls == []


def test_player_messages_use_player_prompt_and_persona(sample_data, sample_snapshot):
    core = core_from_sample(sample_data)
    sports = get_persona("sports_fan")
    view = build_turn_view(core, sample_snapshot, sports, set(), set(), 0)
    messages = build_player_messages(sports, view)
    system, user = messages[0]["content"], messages[1]["content"]
    assert "sports_fan" in system
    assert "sports fan" in system
    assert "3 misses in a row" in system
    assert "<turn>" in user and '"remaining"' in user
    assert '"pattern"' in user and '"miss_limit": 3' in user
