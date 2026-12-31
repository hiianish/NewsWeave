from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import httpx
import pytest

from newsweave.config import load_config
from newsweave.creator import generate_puzzle
from newsweave.creator.models import ClueGenerationError, CreatorError
from newsweave.creator.selector import default_v0_policy
from newsweave.llm import LLMClient
from newsweave.validation.rules import check_core_safe

ROOT = Path(__file__).resolve().parents[1]
RELEASE_CONFIG = load_config(ROOT / "configs" / "release.yaml")


def proposals_for(snapshot) -> dict[str, list[dict]]:
    grouped: dict[str, list] = {}
    for article in snapshot.articles:
        grouped.setdefault(article.topic, []).append(article)
    sports, ent, ca = grouped["sports"], grouped["entertainment"], grouped["current_affairs"]

    def prop(answer, article, basis, salience=4, clueability=4):
        return {
            "answer": answer,
            "article_id": article.article_id,
            "evidence_quote": article.title,
            "suggested_basis": basis,
            "proper_noun": True,
            "salience": salience,
            "clueability": clueability,
        }

    return {
        "sports": [
            prop("WICKET", sports[0], "body", 5, 5),
            prop("MEDAL", sports[1], "body", 4, 5),
            prop("SPRINTER", sports[1], "headline", 4, 4),
        ],
        "entertainment": [
            prop("TRAILER", ent[0], "body", 5, 5),
            prop("ALBUM", ent[1], "headline", 4, 4),
            prop("ACTOR", ent[2], "headline", 4, 4),
            prop("SINGER", ent[3], "headline", 3, 4),
        ],
        "current_affairs": [
            prop("BUDGET", ca[0], "body", 4, 4),
            prop("MERGER", ca[1], "headline", 4, 4),
        ],
    }


def extract_block(content: str, tag: str):
    match = re.search(rf"<{tag}>\s*(.*?)\s*</{tag}>", content, flags=re.DOTALL)
    assert match, f"missing <{tag}> block"
    return json.loads(match.group(1))


class ScriptedLLM:
    """Deterministic fake OpenCode Go transport for the creator pipeline."""

    def __init__(self, snapshot, mode: str = "ok"):
        self.snapshot = snapshot
        self.mode = mode
        self.proposals = proposals_for(snapshot)
        self.kinds: list[str] = []
        self.requests: list[dict] = []
        self.writer_counts: Counter[str] = Counter()
        self.judge_counts: Counter[str] = Counter()

    def _response(self, payload: dict) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "fake-model",
                "choices": [{"message": {"role": "assistant", "content": json.dumps(payload)}}],
                "usage": {
                    "prompt_tokens": 80,
                    "completion_tokens": 20,
                    "total_tokens": 100,
                    "opencode": {"list_cost": 0.00005, "allowance": 0.00005, "billing_source": "go"},
                },
            },
        )

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        rf = body.get("response_format") or {}
        schema_name = (rf.get("json_schema") or {}).get("name", "")
        self.kinds.append(schema_name)
        messages = body["messages"]

        if schema_name == "CandidateBatch":
            user = messages[-1]["content"]
            topic = re.search(r'topic="([a-z_]+)"', user).group(1)
            return self._response({"candidates": self.proposals.get(topic, [])})

        if schema_name == "ClueDraft":
            target_msg = next(m for m in reversed(messages) if "<target>" in m["content"])
            target = extract_block(target_msg["content"], "target")
            answer = target["answer"]
            planned_basis = target["planned_basis"]
            headline = target["source_headline"]
            self.writer_counts[answer] += 1
            attempt = self.writer_counts[answer]
            if self.mode == "always_leak" or self.mode == "writer_leak_once" and attempt == 1:
                clue = f"{answer} reported today"
            elif self.mode == "judge_reject_sprinter" and answer == "SPRINTER" and attempt == 1:
                clue = "Reported development from the news day"
            else:
                clue = "Reported development from the news day"
                if attempt > 1:
                    clue += " again"
            return self._response(
                {
                    "clue": clue,
                    "basis": planned_basis,
                    "evidence_quote": headline,
                    "answer_in_headline": False,
                }
            )

        if schema_name == "ClueJudgement":
            judge_msg = next(m for m in reversed(messages) if "<judge_input>" in m["content"])
            payload = extract_block(judge_msg["content"], "judge_input")
            answer = payload["answer"]
            claimed = payload["claimed_basis"]
            self.judge_counts[answer] += 1
            count = self.judge_counts[answer]
            if self.mode == "judge_reject_sprinter" and answer == "SPRINTER" and count == 1:
                judgement = {
                    "accuracy": 1,
                    "fairness": 2,
                    "nontriviality": 2,
                    "clarity_interest": 2,
                    "basis_judged": claimed,
                    "reason": "claim is not supported by the source",
                }
            else:
                judgement = {
                    "accuracy": 2,
                    "fairness": 2,
                    "nontriviality": 2,
                    "clarity_interest": 2,
                    "basis_judged": claimed,
                    "reason": "accurate and fair",
                }
            return self._response(judgement)

        raise AssertionError(f"unexpected schema name: {schema_name!r}")


def make_client(fake: ScriptedLLM) -> LLMClient:
    return LLMClient(
        api_key="test-key",
        transport=httpx.MockTransport(fake.handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )


def test_generate_puzzle_happy_path(sample_snapshot):
    fake = ScriptedLLM(sample_snapshot)
    client = make_client(fake)
    try:
        result = generate_puzzle(
            sample_snapshot.news_date,
            sample_snapshot,
            client=client,
            llm_config=RELEASE_CONFIG.llm,
            policy=default_v0_policy(),
            puzzle_id="draft-test",
            seed=3,
        )
    finally:
        client.close()

    core = result.puzzle
    core_dict = core.model_dump(mode="json")
    assert check_core_safe(core_dict) == []
    assert core.puzzle_id == "draft-test"
    assert core.news_date == sample_snapshot.news_date
    assert len(core.grid) == 9
    assert len(core.words) == 8
    assert {w.answer for w in core.words} == {
        "WICKET",
        "MEDAL",
        "SPRINTER",
        "TRAILER",
        "ALBUM",
        "ACTOR",
        "BUDGET",
        "MERGER",
    }
    assert all(w.source.published_date == core.news_date for w in core.words)

    assert result.plan.requested_topic == {"sports": 3, "entertainment": 3, "current_affairs": 2, "other": 0}
    assert result.plan.requested_body_basis == {"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 0}
    assert result.plan.actual_topic == {"sports": 3, "entertainment": 3, "current_affairs": 2, "other": 0}
    assert result.plan.actual_body_basis == {"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 0}
    assert result.plan.deviations == []
    assert result.attempts == 1
    assert result.candidate_pool_size == 9

    assert len(result.internal_words) == 8
    for record in result.internal_words:
        assert record.clue_attempts == 1
        assert record.judge_scores["accuracy"] == 2
        assert record.judge_scores["basis_judged"] == record.planned_basis
        assert record.evidence_quote in (
            next(a for a in sample_snapshot.articles if a.article_id == record.article_id).title
        )
        assert record.clue.strip() and record.answer not in record.clue.upper().replace(" ", "")

    internal_dicts = result.internal_word_dicts()
    assert all("_internal" in d for d in internal_dicts)
    assert all("_internal" not in w for w in core_dict["words"])

    kinds = Counter(fake.kinds)
    assert kinds == {"CandidateBatch": 3, "ClueDraft": 8, "ClueJudgement": 8}
    # Role models are actually used: creator for mining/clues, judge for scoring.
    for body, kind in zip(fake.requests, fake.kinds, strict=True):
        if kind in ("CandidateBatch", "ClueDraft"):
            assert body["model"] == "deepseek-v4.1-flash"
        else:
            assert body["model"] == "claude-haiku-5-5"
            assert "temperature" not in body


def test_pipeline_repairs_clue_that_leaks_answer(sample_snapshot):
    fake = ScriptedLLM(sample_snapshot, mode="writer_leak_once")
    client = make_client(fake)
    try:
        result = generate_puzzle(
            sample_snapshot.news_date,
            sample_snapshot,
            client=client,
            llm_config=RELEASE_CONFIG.llm,
            policy=default_v0_policy(),
            puzzle_id="draft-repair",
        )
    finally:
        client.close()
    assert check_core_safe(result.puzzle.model_dump(mode="json")) == []
    assert all(w.clue_attempts == 2 for w in result.internal_words)
    kinds = Counter(fake.kinds)
    assert kinds == {"CandidateBatch": 3, "ClueDraft": 16, "ClueJudgement": 8}
    # second writer call for each word must contain the repair feedback
    repair_requests = [r for r in fake.requests if r["messages"][-1]["role"] == "user" and "rejected" in r["messages"][-1]["content"]]
    assert len(repair_requests) == 8


def test_pipeline_rewrites_clue_after_judge_rejection(sample_snapshot):
    fake = ScriptedLLM(sample_snapshot, mode="judge_reject_sprinter")
    client = make_client(fake)
    try:
        result = generate_puzzle(
            sample_snapshot.news_date,
            sample_snapshot,
            client=client,
            llm_config=RELEASE_CONFIG.llm,
            policy=default_v0_policy(),
            puzzle_id="draft-judge-repair",
        )
    finally:
        client.close()
    assert check_core_safe(result.puzzle.model_dump(mode="json")) == []
    attempts = {w.answer: w.clue_attempts for w in result.internal_words}
    assert attempts["SPRINTER"] == 2
    assert sum(attempts.values()) == 9
    assert fake.judge_counts["SPRINTER"] == 2
    assert sum(fake.judge_counts.values()) == 9
    kinds = Counter(fake.kinds)
    assert kinds == {"CandidateBatch": 3, "ClueDraft": 9, "ClueJudgement": 9}
    # the rewritten SPRINTER clue must have received the judge's rejection reason
    feedback_seen = any(
        m["role"] == "user"
        and m["content"].startswith("Your previous clue was rejected")
        and "accuracy scored 1/2" in m["content"]
        for r in fake.requests
        for m in r["messages"]
    )
    assert feedback_seen


def test_pipeline_fails_loudly_when_clue_never_passes(sample_snapshot):
    fake = ScriptedLLM(sample_snapshot, mode="always_leak")
    client = make_client(fake)
    policy = default_v0_policy()
    policy.retry_budget = {"clue_rewrites": 1, "layout_restarts": 1}
    try:
        with pytest.raises(ClueGenerationError) as exc_info:
            generate_puzzle(
                sample_snapshot.news_date,
                sample_snapshot,
                client=client,
                llm_config=RELEASE_CONFIG.llm,
                policy=policy,
                puzzle_id="draft-fail",
            )
    finally:
        client.close()
    assert "clue rejected" in str(exc_info.value).lower()
    assert Counter(fake.kinds) == {"CandidateBatch": 3, "ClueDraft": 1}


def test_snapshot_date_mismatch_raises(sample_snapshot):
    fake = ScriptedLLM(sample_snapshot)
    client = make_client(fake)
    try:
        with pytest.raises(CreatorError):
            generate_puzzle(
                "2026-12-29",
                sample_snapshot,
                client=client,
                llm_config=RELEASE_CONFIG.llm,
                policy=default_v0_policy(),
            )
    finally:
        client.close()
