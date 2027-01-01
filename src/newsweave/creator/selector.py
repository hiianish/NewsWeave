"""Word selection: turn a verified candidate pool into 8 words that fit the policy plan."""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable

from ..schemas import TOPIC_ORDER, Policy
from .models import Candidate, SelectedWord, SelectionError, SelectionResult, Slot


def default_v0_policy() -> Policy:
    """Initial creator policy (v0) documented in PRD §10.2."""
    return Policy(
        topic_target={"sports": 3, "entertainment": 3, "current_affairs": 2, "other": 0},
        body_basis_target={"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 0},
    )


def _validate_policy(policy: Policy) -> tuple[dict[str, int], dict[str, int]]:
    for mapping_name, mapping in (
        ("topic_target", policy.topic_target),
        ("body_basis_target", policy.body_basis_target),
    ):
        extra = set(mapping) - set(TOPIC_ORDER)
        if extra:
            raise SelectionError(f"{mapping_name} has unknown topics: {', '.join(sorted(extra))}")
    targets: dict[str, int] = {}
    body_targets: dict[str, int] = {}
    for topic in TOPIC_ORDER:
        target = int(policy.topic_target.get(topic, 0))
        body = int(policy.body_basis_target.get(topic, 0))
        if target < 0 or body < 0:
            raise SelectionError(f"negative target for {topic}")
        if body > target:
            raise SelectionError(f"body_basis_target[{topic}] ({body}) exceeds topic_target ({target})")
        if topic == "other" and body != 0:
            raise SelectionError("other-topic words must be headline-basis (body_basis_target[other] must be 0)")
        targets[topic] = target
        body_targets[topic] = body
    if sum(targets.values()) != 8:
        raise SelectionError(f"topic_target must sum to 8, got {sum(targets.values())}")
    return targets, body_targets


def _weight(policy: Policy, key: str, default: float) -> float:
    raw = policy.selection_weights.get(key, default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _is_usable(c: Candidate, *, banned: set[str], used: set[str]) -> bool:
    if c.answer in banned or c.answer in used:
        return False
    if not (3 <= len(c.answer) <= 9):
        return False
    if c.topic == "other" and c.suggested_basis != "headline":
        return False
    return c.suggested_basis in ("headline", "body")


def _score(
    c: Candidate,
    policy: Policy,
    *,
    source_used: Counter[str],
    recent_answers: set[str],
    selected_letters: set[str] | None = None,
    explore: bool = False,
) -> float:
    salience_w = _weight(policy, "salience", 0.35)
    clueability_w = _weight(policy, "clueability", 0.25)
    proper_w = _weight(policy, "proper_noun_preference", 0.10)
    headline_penalty = _weight(policy, "literal_headline_penalty", 0.15)
    diversity_w = _weight(policy, "source_diversity", 0.15)

    score = salience_w * (c.salience / 5.0) + clueability_w * (c.clueability / 5.0)
    if c.proper_noun:
        score += proper_w
    if c.in_headline:
        score -= headline_penalty
    if source_used[c.article_id] == 0:
        score += diversity_w
    score -= 0.05 * source_used[c.article_id]
    if c.answer in recent_answers:
        score -= 1.0
    # Mild layout-friendliness preference: very long words are harder to pack into 9x9.
    if len(c.answer) <= 7:
        score += 0.06 if explore else 0.03
    else:
        score -= 0.03 * (len(c.answer) - 7)
    # During retry exploration, prefer words whose letters can cross words already picked.
    if explore and selected_letters:
        letters = set(c.answer)
        if letters:
            score += 0.30 * (len(letters & selected_letters) / len(letters))
    return score


def select_words(
    candidates: Iterable[Candidate],
    policy: Policy,
    *,
    recent_answers: Iterable[str] | None = None,
    banned_answers: Iterable[str] | None = None,
    rng: random.Random | None = None,
    guidance: str = "",
) -> SelectionResult:
    """Select 8 candidates for the policy's topic/basis plan.

    Exact bucket (topic, basis) candidates are preferred. If a bucket is empty, fallback stages
    fill the slot from the same topic (other basis), then the same basis in another topic, then
    any usable candidate; each fallback is logged as a plan deviation and the word's actual
    basis becomes its feasible ``suggested_basis``.
    """
    del guidance  # reserved for future prompt/weight use in this deterministic selector
    targets, body_targets = _validate_policy(policy)
    recent = {a.strip().upper() for a in (recent_answers or set())}
    banned = {a.strip().upper() for a in (banned_answers or set())}
    pool = [c for c in candidates if isinstance(c, Candidate)]

    plan_slots: list[Slot] = []
    for topic in TOPIC_ORDER:
        body_count = body_targets[topic]
        headline_count = targets[topic] - body_count
        plan_slots.extend(Slot(topic=topic, basis="body") for _ in range(body_count))
        plan_slots.extend(Slot(topic=topic, basis="headline") for _ in range(headline_count))

    # Order processing by scarcity of the exact bucket to protect constrained classes.
    availability: Counter[tuple[str, str]] = Counter()
    for c in pool:
        if _is_usable(c, banned=banned, used=set()):
            availability[(c.topic, c.suggested_basis)] += 1
    topic_index = {t: i for i, t in enumerate(TOPIC_ORDER)}
    basis_index = {"body": 0, "headline": 1}
    ordered_slots = sorted(
        plan_slots,
        key=lambda s: (availability[(s.topic, s.basis)], topic_index[s.topic], basis_index[s.basis]),
    )

    selected: list[SelectedWord] = []
    selected_answers: set[str] = set()
    selected_letters: set[str] = set()
    source_used: Counter[str] = Counter()
    deviations: list[str] = []

    def choose(options: list[Candidate]) -> Candidate:
        explore = rng is not None
        scored = sorted(
            options,
            key=lambda c: (
                -_score(
                    c,
                    policy,
                    source_used=source_used,
                    recent_answers=recent,
                    selected_letters=selected_letters,
                    explore=explore,
                ),
                c.answer,
            ),
        )
        if rng is not None and len(scored) > 1:
            top = scored[: min(6, len(scored))]
            return rng.choice(top)
        return scored[0]

    for slot in ordered_slots:
        usable = [c for c in pool if _is_usable(c, banned=banned, used=selected_answers)]
        if not usable:
            raise SelectionError(
                f"no candidates left to fill slot {slot.topic}/{slot.basis} "
                f"({len(selected)} of {len(plan_slots)} slots filled)"
            )
        exact = [c for c in usable if c.topic == slot.topic and c.suggested_basis == slot.basis]
        if exact:
            chosen = choose(exact)
        else:
            fallbacks = [
                ("same topic, other basis", [c for c in usable if c.topic == slot.topic]),
                ("same basis, other topic", [c for c in usable if c.suggested_basis == slot.basis]),
                ("any remaining candidate", usable),
            ]
            chosen = None
            fallback_reason = ""
            for reason, options in fallbacks:
                if options:
                    chosen = choose(options)
                    fallback_reason = reason
                    break
            if chosen is None:  # pragma: no cover - usable was non-empty above
                raise SelectionError(f"could not fill slot {slot.topic}/{slot.basis}")
            deviations.append(
                f"slot {slot.topic}/{slot.basis} filled by {chosen.answer} "
                f"({chosen.topic}/{chosen.suggested_basis}) via {fallback_reason}"
            )

        planned_basis = chosen.suggested_basis
        deviation: str | None = None
        if chosen.topic != slot.topic or chosen.suggested_basis != slot.basis:
            deviation = (
                f"wanted {slot.topic}/{slot.basis}, used {chosen.topic}/{chosen.suggested_basis}"
            )
        if chosen.answer in recent:
            note = f"{chosen.answer}: reused recent answer (no non-recent alternative found)"
            deviations.append(note)
            deviation = (deviation + "; " if deviation else "") + "recent answer reused"

        selected.append(
            SelectedWord(
                candidate=chosen,
                slot_topic=slot.topic,
                slot_basis=slot.basis,
                planned_basis=planned_basis,
                deviation=deviation,
            )
        )
        selected_answers.add(chosen.answer)
        selected_letters.update(chosen.answer)
        source_used[chosen.article_id] += 1

    return SelectionResult(words=selected, deviations=deviations, slots_requested=plan_slots)
