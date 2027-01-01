"""Code-written improvement log and evaluation report helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..player.personas import PERSONA_ORDER


def _fmt_value(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 120 else text[:117] + "..."


def _persona_row(name: str, entry: dict[str, Any]) -> str:
    solved = entry["solved"].get(name, 0)
    excess = entry["excess"].get(name, 0)
    if entry["in_band"].get(name):
        verdict = "in band"
    elif solved < 5:
        verdict = f"too hard (-{excess})"
    else:
        verdict = f"too easy (+{excess})"
    persona_meta = entry.get("personas", {}).get(name, {})
    attempts = persona_meta.get("attempts", "?")
    gave_up = persona_meta.get("gave_up", "?")
    return f"| {name} | {solved} | 5-6 | {verdict} | {attempts} | {gave_up} |"


def render_improvement_log(entries: list[dict[str, Any]]) -> str:
    lines: list[str] = []
    lines.append("# Improvement Log")
    lines.append("")
    lines.append(
        "_Written by NewsWeave. Solved counts, reward, state diffs and hashes are computed by code; "
        "diagnosis, hypothesis and expected effect are the meta-improver's text._"
    )
    lines.append("")
    lines.append("Reward per round = `band_hits - band_excess` (max 3; every persona outside the 5-6 band lowers it).")
    lines.append("")
    lines.append("| Round | News date | Solved (sports / ent / CA) | Reward | Band hits | Excess | State |")
    lines.append("|---|---|---|---|---|---|---|")
    for entry in entries:
        solved = entry["solved"]
        solved_text = f"{solved.get('sports_fan', 0)} / {solved.get('entertainment_fan', 0)} / {solved.get('current_affairs_fan', 0)}"
        lines.append(
            f"| {entry['round']} | {entry['news_date']} | {solved_text} | {entry['reward']} | "
            f"{entry['band_hits']} | {entry['band_excess']} | {entry['state_before']['label']} -> {entry['state_after']['label']} |"
        )
    lines.append("")
    for entry in entries:
        lines.append(
            f"## Round {entry['round']} — {entry['news_date']} — puzzle `{entry['puzzle_id']}` — "
            f"state {entry['state_before']['label']} -> {entry['state_after']['label']}"
        )
        lines.append("")
        lines.append("| Persona | Solved | Target | Result | Attempts | Gave up |")
        lines.append("|---|---|---|---|---|---|")
        for name in PERSONA_ORDER:
            lines.append(_persona_row(name, entry))
        lines.append("")
        lines.append(
            f"- **Reward:** {entry['reward']} (band_hits {entry['band_hits']}, band_excess {entry['band_excess']})"
        )
        lines.append(f"- **Diagnosis:** {entry.get('diagnosis') or '(none)'}")
        if entry.get("hypothesis"):
            lines.append(f"- **Hypothesis:** {entry['hypothesis']}")
        lines.append("- **Changes applied:**")
        changes = entry.get("changes") or []
        if not changes:
            note = " (fallback no-op)" if entry.get("fallback_noop") else ""
            lines.append(f"  - No changes applied{note}.")
        else:
            for change in changes:
                lines.append(
                    f"  - `{change['path']}`: {_fmt_value(change.get('old'))} -> {_fmt_value(change.get('new'))}"
                )
            if entry.get("fallback_noop"):
                lines.append("  - (fallback no-op: the proposed patch was rejected)")
        if entry.get("expected_effect"):
            expected = "; ".join(f"{k}: {v}" for k, v in entry["expected_effect"].items())
            lines.append(f"- **Expected effect:** {expected}")
        lines.append(
            f"- **State hash:** `{entry['state_before']['label']} {entry['state_before']['hash'][:12]}...` -> "
            f"`{entry['state_after']['label']} {entry['state_after']['hash'][:12]}...`"
        )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_improvement_log(
    entries: list[dict[str, Any]], *, run_dir: str | Path, report_dir: str | Path | None = None
) -> list[Path]:
    """Write improvement_log.md/.json to run_dir and optionally copy to report_dir."""
    written: list[Path] = []
    markdown = render_improvement_log(entries)
    json_payload = json.dumps({"entries": entries}, indent=2, ensure_ascii=False)

    dirs = [Path(run_dir)]
    if report_dir is not None and Path(report_dir) != Path(run_dir):
        dirs.append(Path(report_dir))
    for directory in dirs:
        directory.mkdir(parents=True, exist_ok=True)
        md_path = directory / "improvement_log.md"
        json_path = directory / "improvement_log.json"
        md_path.write_text(markdown, encoding="utf-8")
        json_path.write_text(json_payload, encoding="utf-8")
        written.extend([md_path, json_path])
    return written


def _aggregate(puzzles: list[dict[str, Any]]) -> dict[str, Any]:
    count = len(puzzles) or 1
    mean_solved = {
        name: round(sum(p["solved"].get(name, 0) for p in puzzles) / count, 3)
        for name in PERSONA_ORDER
    }
    return {
        "puzzles": len(puzzles),
        "mean_reward": round(sum(p["reward"] for p in puzzles) / count, 3),
        "total_band_hits": sum(p["band_hits"] for p in puzzles),
        "total_band_excess": sum(p["band_excess"] for p in puzzles),
        "in_band_personas": sum(
            1 for p in puzzles for name in PERSONA_ORDER if p["in_band"].get(name)
        ),
        "mean_solved": mean_solved,
        "unsupported_solves": sum(p["unsupported_solves"] for p in puzzles),
        "reveal_assisted_solves": sum(p["reveal_assisted_solves"] for p in puzzles),
    }


def _solved_text(solved: dict[str, int]) -> str:
    return (
        f"{solved.get('sports_fan', 0)} / {solved.get('entertainment_fan', 0)} / "
        f"{solved.get('current_affairs_fan', 0)}"
    )


def render_eval_report(
    final_payload: dict[str, Any], baseline_payload: dict[str, Any] | None
) -> str:
    final_agg = _aggregate(final_payload["puzzles"])
    lines: list[str] = []
    lines.append("# Evaluation Report")
    lines.append("")
    lines.append(
        "_Written by NewsWeave. Solved counts, rewards, diffs and hashes are computed by code; "
        "the final files are the untouched spec-exact puzzle JSONs._"
    )
    lines.append("")
    lines.append(
        f"- Final creator: **{final_payload['state_label']}** "
        f"(`{final_payload['state_hash'][:16]}...`), player manifest "
        f"`{final_payload['player_manifest_hash'][:16]}...`"
    )
    lines.append(f"- Final dates: {', '.join(final_payload['dates'])}")
    if baseline_payload is not None:
        lines.append(
            f"- Baseline creator: **{baseline_payload['state_label']}** "
            f"(`{baseline_payload['state_hash'][:16]}...`) on the same unseen dates"
        )
    lines.append("")
    lines.append("## Final run (v5)")
    lines.append("")
    lines.append("| Puzzle | News date | Solved (sports / ent / CA) | Reward | Band hits | Excess | Unsupported | Reveal-assisted |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for puzzle in final_payload["puzzles"]:
        lines.append(
            f"| {puzzle['puzzle_id']} | {puzzle['news_date']} | {_solved_text(puzzle['solved'])} | "
            f"{puzzle['reward']} | {puzzle['band_hits']} | {puzzle['band_excess']} | "
            f"{puzzle['unsupported_solves']} | {puzzle['reveal_assisted_solves']} |"
        )
    lines.append("")
    lines.append(
        f"**Final aggregate:** mean reward {final_agg['mean_reward']}, "
        f"in-band personas {final_agg['in_band_personas']}/{final_agg['puzzles'] * 3}, "
        f"mean solved {final_agg['mean_solved']}"
    )
    lines.append("")
    if baseline_payload is not None:
        baseline_agg = _aggregate(baseline_payload["puzzles"])
        lines.append("## Held-out comparison: v0 baseline vs v5 final")
        lines.append("")
        lines.append("| Puzzle | News date | v0 solved | v0 reward | v5 solved | v5 reward | Δ reward |")
        lines.append("|---|---|---|---|---|---|---|")
        for base, final in zip(
            baseline_payload["puzzles"], final_payload["puzzles"], strict=True
        ):
            lines.append(
                f"| {final['puzzle_id']} | {final['news_date']} | {_solved_text(base['solved'])} | "
                f"{base['reward']} | {_solved_text(final['solved'])} | {final['reward']} | "
                f"{final['reward'] - base['reward']:+d} |"
            )
        lines.append("")
        lines.append("| Metric | v0 baseline | v5 final | Δ |")
        lines.append("|---|---|---|---|")
        for key in ("mean_reward", "total_band_hits", "total_band_excess", "in_band_personas"):
            lines.append(
                f"| {key} | {baseline_agg[key]} | {final_agg[key]} | "
                f"{final_agg[key] - baseline_agg[key]:+}"
            )
        lines.append(
            f"| mean_solved | {baseline_agg['mean_solved']} | {final_agg['mean_solved']} | — |"
        )
        lines.append("")
        lines.append(
            f"**Comparison:** mean reward {baseline_agg['mean_reward']:.2f} -> "
            f"{final_agg['mean_reward']:.2f} "
            f"({final_agg['mean_reward'] - baseline_agg['mean_reward']:+.2f}); in-band personas "
            f"{baseline_agg['in_band_personas']}/{baseline_agg['puzzles'] * 3} -> "
            f"{final_agg['in_band_personas']}/{final_agg['puzzles'] * 3}."
        )
        lines.append("")
    lines.append("## Clue quality (independent judge means, 0-2)")
    lines.append("")
    lines.append("| Puzzle | accuracy | fairness | nontriviality | clarity_interest |")
    lines.append("|---|---|---|---|---|")
    for puzzle in final_payload["puzzles"]:
        means = puzzle.get("judge_means") or {}
        lines.append(
            f"| {puzzle['puzzle_id']} | {means.get('accuracy', '-')} | {means.get('fairness', '-')} | "
            f"{means.get('nontriviality', '-')} | {means.get('clarity_interest', '-')} |"
        )
    lines.append("")
    lines.append("## Notes")
    lines.append("")
    lines.append(
        "- The player is frozen and identical in the loop, final run and baseline "
        "(same manifest hash); only the creator state changes."
    )
    lines.append(
        "- Reward per puzzle = `band_hits - band_excess`; a persona is in band at 5 or 6 solved of 8."
    )
    lines.append(
        "- Unsupported = body-basis solve by a persona without body access and with zero revealed "
        "letters; reveal-assisted = solve after crossing letters were revealed."
    )
    lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_eval_report(
    final_outcome: Any,
    baseline_outcome: Any | None,
    *,
    report_dir: str | Path = "reports",
) -> list[Path]:
    """Write eval_report.md/.json comparing the final run with the optional v0 baseline."""
    final_payload = {
        "kind": final_outcome.kind,
        "state_label": final_outcome.state.label,
        "state_hash": final_outcome.state.hash,
        "player_manifest_hash": final_outcome.puzzles[0].bundle.player_manifest_hash,
        "dates": [p.news_date for p in final_outcome.puzzles],
        "puzzles": [p.summary() for p in final_outcome.puzzles],
    }
    final_payload["aggregate"] = _aggregate(final_payload["puzzles"])
    baseline_payload = None
    if baseline_outcome is not None:
        baseline_payload = {
            "kind": baseline_outcome.kind,
            "state_label": baseline_outcome.state.label,
            "state_hash": baseline_outcome.state.hash,
            "player_manifest_hash": baseline_outcome.puzzles[0].bundle.player_manifest_hash,
            "dates": [p.news_date for p in baseline_outcome.puzzles],
            "puzzles": [p.summary() for p in baseline_outcome.puzzles],
        }
        baseline_payload["aggregate"] = _aggregate(baseline_payload["puzzles"])

    directory = Path(report_dir)
    directory.mkdir(parents=True, exist_ok=True)
    markdown = render_eval_report(final_payload, baseline_payload)
    json_payload: dict[str, Any] = {"final": final_payload}
    if baseline_payload is not None:
        json_payload["baseline"] = baseline_payload
    md_path = directory / "eval_report.md"
    json_path = directory / "eval_report.json"
    md_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(json.dumps(json_payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return [md_path, json_path]
