"""Creator pipeline v0: mine -> select -> layout -> write clues -> judge -> repair."""

from __future__ import annotations

import random

from ..config import TOPICS, LLMConfig, parse_iso_date
from ..llm import LLMClient, LLMError, make_session_id
from ..schemas import TOPIC_ORDER, Article, NewsSnapshot, Policy, PuzzleCore
from ..validation.rules import check_core_safe
from .candidate_miner import mine_candidates
from .clue_writer import build_clue_messages, request_clue, validate_clue_draft
from .layout import solve_layout
from .models import (
    CandidateMiningError,
    ClueGenerationError,
    ClueResult,
    CreatorError,
    GenerationResult,
    InternalWordRecord,
    PlanSummary,
    SelectedWord,
    SelectionError,
)
from .quality_judge import judge_clue, rejection_reasons, to_judge_scores
from .selector import default_v0_policy, select_words
from .text import normalize_ws


def _generate_clue_result(
    client: LLMClient,
    llm_config: LLMConfig,
    policy: Policy,
    *,
    guidance: dict[str, str],
    lessons: list[str],
    selected: SelectedWord,
    article: Article,
    news_date: str,
) -> tuple[ClueResult | None, str | None]:
    """Write and judge one clue, repairing up to the configured attempt budget."""
    answer = selected.candidate.answer
    planned_basis = selected.planned_basis
    creator_role = llm_config.creator
    judge_role = llm_config.judge
    try:
        max_attempts = max(1, int(policy.retry_budget.get("clue_rewrites", 3) or 3))
    except (TypeError, ValueError):
        max_attempts = 3

    base_messages = build_clue_messages(
        answer=answer,
        planned_basis=planned_basis,
        article=article,
        policy=policy,
        guidance=guidance.get("clue_writer", ""),
        lessons=lessons,
    )
    writer_session = make_session_id(f"clue-{news_date}-{answer}")
    judge_session = make_session_id(f"judge-{news_date}-{answer}")

    feedback: list[str] = []
    last_failure = "no attempt made"
    for attempt in range(1, max_attempts + 1):
        messages = list(base_messages)
        if feedback:
            messages.append(
                {
                    "role": "user",
                    "content": (
                        "Your previous clue was rejected. Fix every issue below and return a "
                        "corrected JSON object:\n- " + "\n- ".join(feedback)
                    ),
                }
            )
        draft = request_clue(client, creator_role, messages=messages, session_id=writer_session)
        errors = validate_clue_draft(
            draft,
            answer=answer,
            planned_basis=planned_basis,
            article=article,
            policy=policy,
        )
        if errors:
            feedback = errors
            last_failure = "; ".join(errors)
            continue

        clue = normalize_ws(draft.clue)
        judgement = judge_clue(
            client,
            judge_role,
            clue=clue,
            answer=answer,
            planned_basis=planned_basis,
            article=article,
            session_id=judge_session,
        )
        reasons = rejection_reasons(judgement, planned_basis)
        if reasons:
            feedback = reasons
            last_failure = "; ".join(reasons)
            continue

        return (
            ClueResult(
                clue=clue,
                basis=draft.basis,
                evidence_quote=normalize_ws(draft.evidence_quote),
                answer_in_headline_draft=draft.answer_in_headline,
                clue_attempts=attempt,
                judge=to_judge_scores(judgement),
            ),
            None,
        )

    return None, f"{answer}: clue rejected after {max_attempts} attempt(s): {last_failure}"


def generate_puzzle(
    news_date: str,
    snapshot: NewsSnapshot,
    *,
    client: LLMClient,
    llm_config: LLMConfig,
    policy: Policy | None = None,
    guidance: dict[str, str] | None = None,
    lessons: list[str] | None = None,
    recent_answers: set[str] | None = None,
    puzzle_id: str = "draft-1",
    seed: int = 0,
    max_body_chars: int = 1100,
    max_layout_nodes: int = 250_000,
) -> GenerationResult:
    """Generate one validated puzzle core (no plays yet) for a snapshot date."""
    canonical = parse_iso_date(news_date).isoformat()
    if snapshot.news_date != canonical:
        raise CreatorError(
            f"snapshot news_date ({snapshot.news_date}) does not match requested date ({canonical})"
        )
    policy = policy or default_v0_policy()
    guidance = dict(guidance or {})
    lessons = list(lessons or [])
    recent = {a.strip().upper() for a in (recent_answers or set())}

    needed_topics = {
        topic
        for topic in TOPICS
        if int(policy.topic_target.get(topic, 0) or 0) > 0
    }
    if not needed_topics:
        raise CreatorError("policy topic_target selects no topics")

    try:
        pool = mine_candidates(
            snapshot,
            client=client,
            role=llm_config.creator,
            guidance=guidance.get("candidate_miner", ""),
            needed_topics=needed_topics,
            max_body_chars=max_body_chars,
        )
    except LLMError as exc:
        raise CandidateMiningError(f"candidate mining failed: {exc}") from exc

    articles = {a.article_id: a for a in snapshot.articles}
    try:
        max_attempts = max(1, int(policy.retry_budget.get("layout_restarts", 20) or 20))
    except (TypeError, ValueError):
        max_attempts = 20

    banned: set[str] = set()
    tried_sets: set[tuple[str, ...]] = set()
    last_error = "unknown"
    attempts_used = 0

    for attempt in range(1, max_attempts + 1):
        attempts_used = attempt
        rng = None if attempt == 1 else random.Random(seed * 10_000 + attempt)
        try:
            selection = select_words(
                pool,
                policy,
                recent_answers=recent,
                banned_answers=banned,
                rng=rng,
                guidance=guidance.get("selector", ""),
            )
        except SelectionError as exc:
            last_error = f"selection failed: {exc}"
            break

        set_key = tuple(sorted(w.candidate.answer for w in selection.words))
        if set_key in tried_sets:
            last_error = "selector produced a duplicate word set"
            continue
        tried_sets.add(set_key)

        layout = solve_layout(
            [w.candidate.answer for w in selection.words], max_nodes=max_layout_nodes
        )
        if layout is None:
            last_error = "layout solver found no valid 9x9 arrangement for the selected word set"
            continue
        placements = layout.placement_by_answer()

        clue_pairs: list[tuple[SelectedWord, ClueResult]] = []
        failed: str | None = None
        for selected in selection.words:
            answer = selected.candidate.answer
            article = articles.get(selected.candidate.article_id)
            if article is None:
                banned.add(answer)
                failed = f"{answer}: source article missing from snapshot"
                break
            result, failure = _generate_clue_result(
                client,
                llm_config,
                policy,
                guidance=guidance,
                lessons=lessons,
                selected=selected,
                article=article,
                news_date=canonical,
            )
            if result is None:
                banned.add(answer)
                failed = failure or f"{answer}: clue generation failed"
                break
            if answer not in placements:
                raise CreatorError(f"layout is missing a placement for {answer}")
            clue_pairs.append((selected, result))

        if failed is not None:
            last_error = f"clue rejected; word banned for retry: {failed}"
            continue

        records: list[tuple[InternalWordRecord, dict]] = []
        for selected, clue_result in clue_pairs:
            cand = selected.candidate
            placement = placements[cand.answer]
            record = InternalWordRecord(
                id=placement.id,
                direction=placement.direction,
                row=placement.row,
                col=placement.col,
                answer=cand.answer,
                clue=clue_result.clue,
                topic=cand.topic,
                source_title=cand.source_title,
                source_url=cand.source_url,
                published_date=cand.published_date,
                article_id=cand.article_id,
                planned_basis=selected.planned_basis,
                evidence_quote=clue_result.evidence_quote,
                in_headline=cand.in_headline,
                clue_attempts=clue_result.clue_attempts,
                judge_scores=clue_result.judge.as_dict(),
                slot_topic=selected.slot_topic,
                slot_basis=selected.slot_basis,
                deviation=selected.deviation,
            )
            records.append((record, record.to_schema_dict()))

        records.sort(key=lambda pair: (int(pair[0].id[:-1]), pair[0].id[-1]))
        core_dict = {
            "puzzle_id": puzzle_id,
            "news_date": canonical,
            "grid": layout.grid,
            "words": [pair[1] for pair in records],
        }
        errors = check_core_safe(core_dict)
        if errors:
            raise CreatorError(
                f"generated puzzle core failed checker-rule validation: {'; '.join(errors)}"
            )
        core = PuzzleCore.model_validate(core_dict)

        actual_topic = {t: 0 for t in TOPIC_ORDER}
        actual_body = {t: 0 for t in TOPIC_ORDER}
        for selected, _ in clue_pairs:
            cand = selected.candidate
            actual_topic[cand.topic] += 1
            if selected.planned_basis == "body":
                actual_body[cand.topic] += 1
        plan = PlanSummary(
            requested_topic={t: int(policy.topic_target.get(t, 0)) for t in TOPIC_ORDER},
            requested_body_basis={t: int(policy.body_basis_target.get(t, 0)) for t in TOPIC_ORDER},
            actual_topic=actual_topic,
            actual_body_basis=actual_body,
            deviations=list(selection.deviations),
        )
        return GenerationResult(
            puzzle=core,
            internal_words=[pair[0] for pair in records],
            plan=plan,
            attempts=attempts_used,
            candidate_pool_size=len(pool),
            seed=seed,
        )

    raise ClueGenerationError(
        f"could not generate a puzzle for {canonical} after {attempts_used} attempt(s); "
        f"last issue: {last_error}"
    )
