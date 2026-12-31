from __future__ import annotations

import random

import pytest

from newsweave.creator.models import Candidate, SelectionError
from newsweave.creator.selector import default_v0_policy, select_words
from newsweave.schemas import Policy


def cand(
    answer: str,
    topic: str,
    basis: str,
    *,
    article_id: str | None = None,
    salience: int = 4,
    clueability: int = 4,
    in_headline: bool | None = None,
    proper_noun: bool = True,
) -> Candidate:
    return Candidate(
        answer=answer,
        article_id=article_id or f"art-{answer.lower()}",
        topic=topic,
        source_title=f"Headline about {answer}",
        source_url=f"https://example.com/{answer.lower()}",
        published_date="2026-12-30",
        evidence_quote=f"Evidence sentence mentions {answer}.",
        suggested_basis=basis,
        proper_noun=proper_noun,
        salience=salience,
        clueability=clueability,
        in_headline=(basis == "headline") if in_headline is None else in_headline,
        length=len(answer),
    )


def full_pool() -> list[Candidate]:
    return [
        # sports: 2 body + 1 headline needed
        cand("WICKET", "sports", "body", salience=5, clueability=5),
        cand("MEDAL", "sports", "body", salience=4, clueability=5),
        cand("SPRINTER", "sports", "headline", salience=5, clueability=5),
        cand("STADIUM", "sports", "headline", salience=3, clueability=4),
        # entertainment: 1 body + 2 headline needed
        cand("TRAILER", "entertainment", "body", salience=5, clueability=5),
        cand("ALBUM", "entertainment", "headline", salience=4, clueability=4),
        cand("ACTOR", "entertainment", "headline", salience=4, clueability=4),
        cand("SINGER", "entertainment", "headline", salience=3, clueability=4),
        # current affairs: 1 body + 1 headline needed
        cand("BUDGET", "current_affairs", "body", salience=4, clueability=4),
        cand("MERGER", "current_affairs", "headline", salience=4, clueability=4),
    ]


def counts(selection) -> tuple[dict[str, int], dict[str, int]]:
    by_topic: dict[str, int] = {}
    by_body: dict[str, int] = {}
    for word in selection.words:
        by_topic[word.candidate.topic] = by_topic.get(word.candidate.topic, 0) + 1
        if word.planned_basis == "body":
            by_body[word.candidate.topic] = by_body.get(word.candidate.topic, 0) + 1
    return by_topic, by_body


def test_default_policy_selects_exact_plan():
    selection = select_words(full_pool(), default_v0_policy())
    assert len(selection.words) == 8
    assert len({w.candidate.answer for w in selection.words}) == 8
    by_topic, by_body = counts(selection)
    assert by_topic == {"sports": 3, "entertainment": 3, "current_affairs": 2}
    assert by_body == {"sports": 2, "entertainment": 1, "current_affairs": 1}
    assert selection.deviations == []
    assert all(w.deviation is None for w in selection.words)
    assert [s.topic for s in selection.slots_requested].count("sports") == 3


def test_fallback_fills_missing_bucket_and_logs_deviation():
    pool = [c for c in full_pool() if not (c.topic == "sports" and c.suggested_basis == "body" and c.answer == "MEDAL")]
    selection = select_words(pool, default_v0_policy())
    assert len(selection.words) == 8
    by_topic, by_body = counts(selection)
    # the missing sports/body slot is filled from the same topic's headline candidate
    assert by_topic["sports"] == 3
    assert by_body.get("sports", 0) == 1
    assert any("sports/body" in d for d in selection.deviations)
    deviated = [w for w in selection.words if w.deviation]
    assert len(deviated) == 1
    assert "wanted sports/body" in deviated[0].deviation


def test_recent_answer_avoided_when_alternative_exists():
    # entertainment/headline has three candidates for two slots; SINGER is the weakest and recent.
    selection = select_words(full_pool(), default_v0_policy(), recent_answers={"SINGER"})
    answers = {w.candidate.answer for w in selection.words}
    assert "SINGER" not in answers
    assert "ALBUM" in answers and "ACTOR" in answers
    assert all("reused recent" not in d for d in selection.deviations)


def test_recent_answer_reused_only_when_forced_and_logged():
    pool = [c for c in full_pool() if not (c.topic == "sports" and c.suggested_basis == "body" and c.answer == "MEDAL")]
    # Now the only two sports/body candidates are... just WICKET; mark it recent.
    selection = select_words(pool, default_v0_policy(), recent_answers={"WICKET"})
    # It may still be picked for a sports body slot (no other body candidate); deviation is logged.
    sports_body = [w for w in selection.words if w.slot_topic == "sports" and w.slot_basis == "body"]
    assert any(w.candidate.answer == "WICKET" and "recent answer reused" in (w.deviation or "") for w in sports_body) or any(
        "reused recent answer" in d for d in selection.deviations
    )


def test_other_body_basis_candidates_are_never_selected():
    pool = full_pool() + [
        cand("QUARTZ", "other", "headline", salience=5, clueability=5),
        cand("FOSSIL", "other", "body", salience=5, clueability=5),
    ]
    selection = select_words(pool, default_v0_policy())
    answers = {w.candidate.answer for w in selection.words}
    assert "FOSSIL" not in answers
    assert all(not (w.candidate.topic == "other" and w.planned_basis == "body") for w in selection.words)


def test_policy_validation_errors():
    good = default_v0_policy()
    bad_cases = [
        Policy(topic_target={"sports": 3}, body_basis_target={}),
        Policy(topic_target={**good.topic_target, "sports": 4}, body_basis_target=good.body_basis_target),
        Policy(topic_target=good.topic_target, body_basis_target={**good.body_basis_target, "sports": 4}),
        Policy(topic_target=good.topic_target, body_basis_target={"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 1}),
        Policy(topic_target={**good.topic_target, "weather": 1}, body_basis_target=good.body_basis_target),
    ]
    for policy in bad_cases:
        with pytest.raises(SelectionError):
            select_words(full_pool(), policy)


def test_insufficient_pool_raises():
    with pytest.raises(SelectionError):
        select_words(full_pool()[:3], default_v0_policy())


def test_seeded_random_selection_is_reproducible():
    pool = full_pool()
    a = select_words(pool, default_v0_policy(), rng=random.Random(7))
    b = select_words(pool, default_v0_policy(), rng=random.Random(7))
    assert [w.candidate.answer for w in a.words] == [w.candidate.answer for w in b.words]
    assert len({w.candidate.answer for w in a.words}) == 8


def test_banned_answers_are_excluded():
    selection = select_words(full_pool(), default_v0_policy(), banned_answers={"ALBUM"})
    answers = {w.candidate.answer for w in selection.words}
    assert "ALBUM" not in answers
    assert "ACTOR" in answers and "SINGER" in answers
