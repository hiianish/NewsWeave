"""Candidate answer mining: deterministic hints + LLM extraction, verified by code."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..config import MODEL_CAPABILITIES, TOPICS, ModelSettings
from ..llm import LLMClient, make_session_id
from ..prompts import load_prompt
from ..schemas import Article, NewsSnapshot
from .models import Candidate, CandidateMiningError
from .text import (
    STOPWORDS,
    contains_whole_word,
    evidence_in_article,
    extract_token_hints,
    find_evidence_sentence,
    normalize_ws,
)

_ANSWER_RE = re.compile(r"^[A-Z]{3,9}$")


class CandidateProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str
    article_id: str
    evidence_quote: str
    suggested_basis: Literal["headline", "body"]
    proper_noun: bool
    salience: int = Field(ge=1, le=5)
    clueability: int = Field(ge=1, le=5)


class CandidateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[CandidateProposal]


_SYSTEM_PROMPT = load_prompt("candidate_miner")


def _effort_for_mining(role: ModelSettings) -> str | None:
    caps = MODEL_CAPABILITIES.get(role.model)
    if caps is not None and "low" in caps["efforts"]:
        return "low"
    return role.effort


def _build_article_payload(article: Article, *, max_body_chars: int, hints_per_article: int) -> dict:
    body_excerpt = normalize_ws(article.body_text)[:max_body_chars]
    return {
        "article_id": article.article_id,
        "title": article.title,
        "section": article.section_id,
        "topic": article.topic,
        "body_excerpt": body_excerpt,
        "token_hints": extract_token_hints(article.title, article.body_text, limit=hints_per_article),
    }


def _verify_proposals(
    proposals: list[CandidateProposal],
    articles_by_id: dict[str, Article],
    *,
    topic: str,
) -> list[Candidate]:
    """Code verification gate for LLM-proposed candidates."""
    verified: list[Candidate] = []
    for proposal in proposals:
        answer = str(proposal.answer or "").strip().upper()
        if not _ANSWER_RE.fullmatch(answer):
            continue
        if answer in STOPWORDS:
            continue
        article = articles_by_id.get(proposal.article_id)
        if article is None or article.topic != topic:
            continue
        haystack = f"{article.title}\n{article.body_text}"
        if not contains_whole_word(haystack, answer):
            continue
        basis = proposal.suggested_basis
        if topic == "other" and basis != "headline":
            continue

        evidence = normalize_ws(proposal.evidence_quote)
        if not evidence or not evidence_in_article(evidence, article.title, article.body_text):
            fallback = find_evidence_sentence(article.body_text, answer)
            if not fallback and contains_whole_word(article.title, answer):
                fallback = article.title
            if not fallback:
                continue
            evidence = normalize_ws(fallback)

        verified.append(
            Candidate(
                answer=answer,
                article_id=article.article_id,
                topic=article.topic,
                source_title=article.title,
                source_url=article.url,
                published_date=article.published_date,
                evidence_quote=evidence,
                suggested_basis=basis,
                proper_noun=bool(proposal.proper_noun),
                salience=int(proposal.salience),
                clueability=int(proposal.clueability),
                in_headline=contains_whole_word(article.title, answer),
                length=len(answer),
            )
        )
    return verified


def _dedupe_and_trim(candidates: list[Candidate], *, max_per_bucket: int) -> list[Candidate]:
    best_by_answer: dict[str, Candidate] = {}
    for cand in candidates:
        key = (cand.salience + cand.clueability, int(cand.proper_noun), cand.clueability, -len(cand.answer))
        existing = best_by_answer.get(cand.answer)
        if existing is None:
            best_by_answer[cand.answer] = cand
        else:
            existing_key = (
                existing.salience + existing.clueability,
                int(existing.proper_noun),
                existing.clueability,
                -len(existing.answer),
            )
            if key > existing_key:
                best_by_answer[cand.answer] = cand

    buckets: dict[str, list[Candidate]] = defaultdict(list)
    for cand in best_by_answer.values():
        buckets[cand.suggested_basis].append(cand)
    trimmed: list[Candidate] = []
    for basis in ("body", "headline"):
        bucket = sorted(
            buckets.get(basis, []),
            key=lambda c: (-(c.salience + c.clueability), -int(c.proper_noun), c.answer),
        )
        trimmed.extend(bucket[:max_per_bucket])
    trimmed.sort(key=lambda c: c.answer)
    return trimmed


def mine_candidates(
    snapshot: NewsSnapshot,
    *,
    client: LLMClient,
    role: ModelSettings,
    guidance: str = "",
    needed_topics: set[str] | None = None,
    max_body_chars: int = 1100,
    hints_per_article: int = 8,
    max_per_bucket: int = 14,
) -> list[Candidate]:
    """Mine a verified candidate pool from one day's snapshot, one LLM call per needed topic."""
    topics = [t for t in TOPICS if (needed_topics is None or t in needed_topics)]
    if not topics:
        raise CandidateMiningError("no topics requested for candidate mining")

    system_prompt = _SYSTEM_PROMPT
    if guidance and guidance.strip():
        system_prompt += f"\n\nEditor guidance:\n{guidance.strip()}"

    all_candidates: list[Candidate] = []
    for topic in topics:
        articles = [a for a in snapshot.articles if a.topic == topic]
        if not articles:
            continue
        articles_by_id = {a.article_id: a for a in articles}
        payload = [
            _build_article_payload(a, max_body_chars=max_body_chars, hints_per_article=hints_per_article)
            for a in articles
        ]
        user_content = (
            f'<articles topic="{topic}" news_date="{snapshot.news_date}">\n'
            f"{json.dumps(payload, ensure_ascii=False)}\n"
            f"</articles>\n"
            f'Extract candidates for topic "{topic}" only, from these articles only.'
        )
        result = client.complete_json(
            model=role.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            schema=CandidateBatch,
            session_id=make_session_id(f"mine-{snapshot.news_date}-{topic}"),
            effort=_effort_for_mining(role),
            temperature=role.temperature,
            seed=role.seed,
            max_tokens=role.max_tokens,
        )
        verified = _verify_proposals(result.parsed.candidates, articles_by_id, topic=topic)
        all_candidates.extend(_dedupe_and_trim(verified, max_per_bucket=max_per_bucket))

    if not all_candidates:
        raise CandidateMiningError(
            f"no verified answer candidates were mined from snapshot {snapshot.news_date}"
        )

    topic_index = {t: i for i, t in enumerate(TOPICS)}
    all_candidates.sort(key=lambda c: (topic_index.get(c.topic, 99), c.suggested_basis, c.answer))
    return all_candidates
