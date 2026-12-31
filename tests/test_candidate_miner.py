from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import httpx
import pytest

from newsweave.config import load_config
from newsweave.creator.candidate_miner import (
    CandidateProposal,
    _verify_proposals,
    mine_candidates,
)
from newsweave.creator.models import CandidateMiningError
from newsweave.llm import LLMClient
from newsweave.schemas import Article, NewsSnapshot

ROOT = Path(__file__).resolve().parents[1]


def chat_json_response(payload: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "deepseek-v4.1-flash",
            "choices": [{"message": {"role": "assistant", "content": json.dumps(payload)}}],
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 50,
                "total_tokens": 150,
                "opencode": {"list_cost": 0.0001, "allowance": 0.0001, "billing_source": "go"},
            },
        },
    )


def articles_by_topic(snapshot: NewsSnapshot) -> dict[str, list[Article]]:
    grouped: dict[str, list[Article]] = {}
    for article in snapshot.articles:
        grouped.setdefault(article.topic, []).append(article)
    return grouped


def proposals_for_sample(snapshot: NewsSnapshot) -> dict[str, list[dict]]:
    grouped = articles_by_topic(snapshot)
    sports = grouped["sports"]
    ent = grouped["entertainment"]
    ca = grouped["current_affairs"]
    return {
        "sports": [
            {
                "answer": "WICKET",
                "article_id": sports[0].article_id,
                "evidence_quote": sports[0].body_text,
                "suggested_basis": "body",
                "proper_noun": False,
                "salience": 5,
                "clueability": 5,
            },
            {
                "answer": "MEDAL",
                "article_id": sports[1].article_id,
                "evidence_quote": "this quote does not appear in the article at all",
                "suggested_basis": "body",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
            {
                "answer": "SPRINTER",
                "article_id": sports[1].article_id,
                "evidence_quote": sports[1].title,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
            {
                "answer": "TRAILER",
                "article_id": sports[0].article_id,
                "evidence_quote": sports[0].title,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
            {
                "answer": "NEWS",
                "article_id": sports[0].article_id,
                "evidence_quote": sports[0].body_text,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 3,
                "clueability": 3,
            },
            {
                "answer": "Last ball",
                "article_id": sports[0].article_id,
                "evidence_quote": sports[0].body_text,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 3,
                "clueability": 3,
            },
            {
                "answer": "WICKET",
                "article_id": "no-such-article",
                "evidence_quote": sports[0].body_text,
                "suggested_basis": "body",
                "proper_noun": False,
                "salience": 3,
                "clueability": 3,
            },
        ],
        "entertainment": [
            {
                "answer": "TRAILER",
                "article_id": ent[0].article_id,
                "evidence_quote": ent[0].body_text,
                "suggested_basis": "body",
                "proper_noun": False,
                "salience": 5,
                "clueability": 5,
            },
            {
                "answer": "ALBUM",
                "article_id": ent[1].article_id,
                "evidence_quote": ent[1].title,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
            {
                "answer": "ACTOR",
                "article_id": ent[2].article_id,
                "evidence_quote": ent[2].title,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
        ],
        "current_affairs": [
            {
                "answer": "BUDGET",
                "article_id": ca[0].article_id,
                "evidence_quote": ca[0].body_text,
                "suggested_basis": "body",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
            {
                "answer": "MERGER",
                "article_id": ca[1].article_id,
                "evidence_quote": ca[1].title,
                "suggested_basis": "headline",
                "proper_noun": False,
                "salience": 4,
                "clueability": 4,
            },
        ],
    }


def make_miner_client(snapshot: NewsSnapshot, captured: list[dict], proposals_by_topic=None):
    proposals_by_topic = proposals_by_topic or proposals_for_sample(snapshot)

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        captured.append(body)
        user_content = body["messages"][-1]["content"]
        match = re.search(r'topic="([a-z_]+)"', user_content)
        topic = match.group(1) if match else ""
        return chat_json_response({"candidates": proposals_by_topic.get(topic, [])})

    return LLMClient(
        api_key="test-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda _: None,
        backoff_base=0,
    )


def test_mine_candidates_verifies_filters_and_falls_back_evidence(sample_snapshot):
    cfg = load_config(ROOT / "configs" / "release.yaml")
    captured: list[dict] = []
    client = make_miner_client(sample_snapshot, captured)
    candidates = mine_candidates(
        sample_snapshot,
        client=client,
        role=cfg.llm.creator,
        needed_topics={"sports", "entertainment", "current_affairs"},
    )

    assert len(captured) == 3  # one call per needed topic; topic "other" (target 0) skipped
    assert all(body["model"] == "deepseek-v4.1-flash" for body in captured)
    assert all(body["response_format"]["type"] == "json_schema" for body in captured)
    schema_names = {
        body["response_format"]["json_schema"]["name"] if "json_schema" in body["response_format"] else ""
        for body in captured
    }
    assert schema_names == {"CandidateBatch"}
    assert all(body["reasoning_effort"] == "low" for body in captured)

    by_answer = {c.answer: c for c in candidates}
    assert set(by_answer) == {
        "WICKET",
        "MEDAL",
        "SPRINTER",
        "TRAILER",
        "ALBUM",
        "ACTOR",
        "BUDGET",
        "MERGER",
    }
    assert "NEWS" not in by_answer  # stopword
    assert by_answer["WICKET"].topic == "sports"
    assert by_answer["WICKET"].suggested_basis == "body"
    assert by_answer["WICKET"].published_date == sample_snapshot.news_date
    assert by_answer["WICKET"].length == 6
    assert by_answer["WICKET"].in_headline is True  # title contains "wicket"
    assert by_answer["SPRINTER"].suggested_basis == "headline"
    assert by_answer["SPRINTER"].in_headline is True

    # Invalid evidence quote is replaced by a real sentence from the article that contains the answer.
    medal = by_answer["MEDAL"]
    assert "MEDAL" in medal.evidence_quote.upper()
    assert medal.evidence_quote in next(
        a.body_text for a in sample_snapshot.articles if a.article_id == medal.article_id
    )


def test_mine_candidates_raises_when_nothing_verifies(sample_snapshot):
    cfg = load_config(ROOT / "configs" / "release.yaml")
    captured: list[dict] = []
    client = make_miner_client(sample_snapshot, captured, {"sports": [], "entertainment": [], "current_affairs": []})
    with pytest.raises(CandidateMiningError):
        mine_candidates(sample_snapshot, client=client, role=cfg.llm.creator)


def test_verify_proposals_rejects_body_basis_for_other_topic():
    body = "The annual festival opened with a parade and a museum exhibition."
    article = Article(
        article_id="guardian:other/1",
        title="Festival opens with parade",
        url="https://www.theguardian.com/world/2026/dec/30/festival-opens",
        published_at="2026-12-30T10:00:00Z",
        published_date="2026-12-30",
        section_id="world",
        topic="other",
        body_text=body,
        word_count=10,
        body_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
    )
    proposals = [
        CandidateProposal(
            answer="FESTIVAL",
            article_id=article.article_id,
            evidence_quote=article.title,
            suggested_basis="body",
            proper_noun=False,
            salience=5,
            clueability=5,
        ),
        CandidateProposal(
            answer="MUSEUM",
            article_id=article.article_id,
            evidence_quote=body,
            suggested_basis="headline",
            proper_noun=False,
            salience=4,
            clueability=4,
        ),
    ]
    verified = _verify_proposals(proposals, {article.article_id: article}, topic="other")
    assert [c.answer for c in verified] == ["MUSEUM"]
    assert verified[0].suggested_basis == "headline"
    assert verified[0].in_headline is False
