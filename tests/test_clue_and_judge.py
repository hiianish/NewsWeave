from __future__ import annotations

import hashlib

from newsweave.creator.clue_writer import ClueDraft, build_clue_messages, validate_clue_draft
from newsweave.creator.quality_judge import (
    ClueJudgement,
    build_judge_messages,
    rejection_reasons,
)
from newsweave.creator.selector import default_v0_policy
from newsweave.schemas import Article


def trailer_article(sample_snapshot) -> Article:
    return next(a for a in sample_snapshot.articles if "trailer" in a.title.lower())


def test_valid_draft_passes_deterministic_checks(sample_snapshot):
    article = trailer_article(sample_snapshot)
    draft = ClueDraft(
        clue="Two-minute preview that broke a one-day viewing record",
        basis="headline",
        evidence_quote=article.title,
        answer_in_headline=True,
    )
    errors = validate_clue_draft(
        draft,
        answer="TRAILER",
        planned_basis="headline",
        article=article,
        policy=default_v0_policy(),
    )
    assert errors == []


def test_clue_checks_reject_leaks_word_limit_basis_and_bad_evidence(sample_snapshot):
    article = trailer_article(sample_snapshot)
    policy = default_v0_policy()

    def check(**overrides):
        data = {
            "clue": "Two-minute preview that broke a one-day viewing record",
            "basis": "headline",
            "evidence_quote": article.title,
            "answer_in_headline": True,
        }
        data.update(overrides)
        return validate_clue_draft(
            ClueDraft(**data),
            answer="TRAILER",
            planned_basis="headline",
            article=article,
            policy=policy,
        )

    assert any("contains the answer" in e for e in check(clue="A trailer arrived online today"))
    assert any("contains the answer" in e for e in check(clue="The preview is a true trailer moment"))
    assert any("maximum is 16" in e for e in check(clue=" ".join(["preview"] * 17)))
    assert any("basis must be 'headline'" in e for e in check(basis="body"))
    assert any("verbatim substring" in e for e in check(evidence_quote="A sentence that is not in the article"))
    assert check(clue="   ") == ["clue is empty"]


def test_other_topic_cannot_use_body_basis():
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
    draft = ClueDraft(
        clue="Annual celebration featuring a street procession",
        basis="body",
        evidence_quote=article.title,
        answer_in_headline=False,
    )
    errors = validate_clue_draft(
        draft, answer="FESTIVAL", planned_basis="body", article=article, policy=default_v0_policy()
    )
    assert any("topic 'other' clues must be headline-basis" in e for e in errors)


def test_clue_messages_include_guidance_lessons_and_style(sample_snapshot):
    article = trailer_article(sample_snapshot)
    policy = default_v0_policy()
    policy.clue_style = {**policy.clue_style, "paraphrase": "high", "tone": "dry-witty", "max_words": 14}
    messages = build_clue_messages(
        answer="TRAILER",
        planned_basis="headline",
        article=article,
        policy=policy,
        guidance="Prefer lead-paragraph facts.",
        lessons=["Avoid vague wording."],
    )
    system = messages[0]["content"]
    user = messages[1]["content"]
    assert "Prefer lead-paragraph facts." in system
    assert "Avoid vague wording." in system
    assert "at most 14 words" in system
    assert "Paraphrase level: high" in system
    assert "Tone: dry-witty" in system
    assert '"planned_basis": "headline"' in user
    assert '"answer": "TRAILER"' in user
    assert '"paraphrase": "high"' in user
    assert article.body_text in user


def test_judge_acceptance_and_rejection_reasons():
    good = ClueJudgement(
        accuracy=2, fairness=2, nontriviality=2, clarity_interest=2, basis_judged="headline", reason="fair"
    )
    assert rejection_reasons(good, "headline") == []

    wrong_basis = ClueJudgement(
        accuracy=2, fairness=2, nontriviality=2, clarity_interest=2, basis_judged="body", reason="body fact"
    )
    reasons = rejection_reasons(wrong_basis, "headline")
    assert any("actually 'body' basis" in r for r in reasons)

    bad = ClueJudgement(
        accuracy=1, fairness=0, nontriviality=0, clarity_interest=0, basis_judged="headline", reason="unsupported"
    )
    reasons = rejection_reasons(bad, "headline")
    text = " | ".join(reasons)
    assert "accuracy" in text and "fairness" in text and "nontriviality" in text and "clarity_interest" in text
    assert "judge reason: unsupported" in text


def test_judge_messages_have_rubric_and_no_creator_rationale(sample_snapshot):
    article = trailer_article(sample_snapshot)
    messages = build_judge_messages(
        clue="Two-minute preview that broke a one-day viewing record",
        answer="TRAILER",
        planned_basis="headline",
        article=article,
    )
    system, user = messages[0]["content"], messages[1]["content"]
    for word in ("accuracy", "fairness", "nontriviality", "clarity_interest", "basis_judged"):
        assert word in system
    assert '"claimed_basis": "headline"' in user
    assert '"answer": "TRAILER"' in user
    assert article.body_text in user
