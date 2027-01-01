"""NewsWeave command line interface."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import typer
from dotenv import load_dotenv

from . import (
    __version__,
)
from .config import (
    ROLE_NAMES,
    ConfigError,
    ReleaseConfig,
    load_config,
    parse_iso_date,
    require_env_key,
)
from .creator import generate_puzzle
from .creator.models import CreatorError
from .creator.selector import default_v0_policy
from .llm import (
    LLMClient,
    LLMError,
    UsageLedger,
    list_go_models,
    make_session_id,
)
from .news.guardian import GuardianError, GuardianSource
from .news.snapshot import SnapshotError, SnapshotStore
from .news.topics import TopicMap, TopicMapError
from .player import (
    PlayerChoiceError,
    PlayerError,
    PlayerManifestError,
    PlayerViewError,
    ensure_frozen_manifest,
    play_puzzle,
)
from .prompts import load_prompt
from .schemas import NewsSnapshot, PuzzleCore, SmokeReply
from .validation.runner import validate_files

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = Path("configs/release.yaml")
DEFAULT_TOPICS = Path("configs/topics.yaml")
DEFAULT_DATA_DIR = Path("data/news")
DEFAULT_SAMPLE = _PROJECT_ROOT / "sample_puzzle.json"

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="NewsWeave - a self-improving daily news crossword engine.",
)


def _load_env() -> None:
    if os.environ.get("NEWSWEAVE_SKIP_DOTENV") == "1":
        return
    load_dotenv()


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"newsweave {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the NewsWeave version and exit.",
    ),
) -> None:
    """NewsWeave CLI."""


@app.command("doctor")
def doctor(
    online: bool = typer.Option(
        False, "--online", help="Also run live smoke tests (needs API keys; makes a few small requests)."
    ),
    date: str | None = typer.Option(
        None, "--date", help="News date to use for the Guardian smoke query (default: yesterday UTC)."
    ),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", help="Path to release.yaml"),
    topics_path: Path = typer.Option(DEFAULT_TOPICS, "--topics", help="Path to topics.yaml"),
) -> None:
    """Check config, topic map, checker parity and (optionally) live API access."""
    _load_env()
    lines: list[tuple[str, str]] = []

    def add(level: str, label: str, detail: str) -> None:
        lines.append((level, f"{level:<4}   {label}: {detail}"))

    cfg: ReleaseConfig | None = None
    try:
        cfg = load_config(config)
    except ConfigError as exc:
        add("FAIL", "config", str(exc))
    else:
        add(
            "PASS",
            "config",
            f"valid - release {cfg.dates.release_date.isoformat()}, "
            f"loop {cfg.dates.loop[0].isoformat()}..{cfg.dates.loop[-1].isoformat()}, "
            f"final {cfg.dates.final[0].isoformat()}..{cfg.dates.final[-1].isoformat()}, "
            f"models {', '.join(cfg.llm.distinct_models())}",
        )

    topics: TopicMap | None = None
    try:
        topics = TopicMap.load(topics_path)
    except TopicMapError as exc:
        add("FAIL", "topics", str(exc))
    else:
        add(
            "PASS",
            "topics",
            f"v{topics.version}; {len(topics.section_to_topic)} sections mapped; "
            f"query sections {sum(len(v) for v in topics.sections_by_topic.values())}",
        )

    if not DEFAULT_SAMPLE.is_file():
        add("FAIL", "sample checker", f"sample puzzle not found at {DEFAULT_SAMPLE}")
    else:
        outcome = validate_files([DEFAULT_SAMPLE], run_official=True)
        if outcome.passed:
            add("PASS", "checker parity", "sample_puzzle.json passes mirror rules and official check_puzzle.py")
        else:
            details = "; ".join(
                f"{r.path.name}: {'; '.join(r.errors)}" + ("" if r.errors else "official checker failed")
                for r in outcome.reports
            )
            add("FAIL", "checker parity", details)

    for env_name in ("GUARDIAN_API_KEY", "OPENCODE_API_KEY"):
        if os.environ.get(env_name, "").strip():
            add("PASS", f"env {env_name}", "set")
        else:
            add("INFO", f"env {env_name}", "not set (needed for live fetch/smoke; add it to .env)")

    if online:
        if cfg is None:
            add("FAIL", "online", "cannot run online checks without a valid config")
        else:
            # 1) OpenCode Go catalogue contains the configured models (public endpoint).
            try:
                catalogue = list_go_models()
                ids = {str(m.get("id")) for m in catalogue if m.get("id")}
                missing = [m for m in cfg.llm.distinct_models() if m not in ids]
                if missing:
                    add("FAIL", "OpenCode Go models", f"not in catalogue: {', '.join(missing)}")
                else:
                    add("PASS", "OpenCode Go models", f"all configured models present in catalogue ({len(catalogue)} models)")
            except LLMError as exc:
                add("FAIL", "OpenCode Go models", str(exc))

            # 2) OpenCode Go chat smoke test for each role config (validates schema + settings + headers).
            api_key = os.environ.get("OPENCODE_API_KEY", "").strip()
            if not api_key:
                add("FAIL", "OpenCode Go smoke", "OPENCODE_API_KEY is not set")
            else:
                ledger = UsageLedger(max_list_price_usd=cfg.budgets.max_list_price_usd)
                try:
                    client = LLMClient(
                        api_key=api_key,
                        base_url=cfg.llm.base_url,
                        max_retries=2,
                        ledger=ledger,
                    )
                except LLMError as exc:
                    add("FAIL", "OpenCode Go smoke", str(exc))
                else:
                    try:
                        for role in ROLE_NAMES:
                            settings = cfg.llm.role(role)
                            try:
                                result = client.complete_json(
                                    model=settings.model,
                                    messages=[
                                        {"role": "system", "content": load_prompt("smoke")},
                                        {"role": "user", "content": "Smoke test. Keep the note short."},
                                    ],
                                    schema=SmokeReply,
                                    session_id=make_session_id(f"smoke-{role}"),
                                    effort=settings.effort,
                                    temperature=settings.temperature,
                                    seed=settings.seed,
                                    max_tokens=settings.max_tokens or 256,
                                )
                            except LLMError as exc:
                                add("FAIL", f"OpenCode Go smoke [{role}]", f"{settings.model}: {exc}")
                            else:
                                add(
                                    "PASS",
                                    f"OpenCode Go smoke [{role}]",
                                    f"{settings.model}: {result.parsed.note!r} "
                                    f"(response model {result.response_model}; "
                                    f"list_cost ${result.usage.list_cost:.4f}, "
                                    f"allowance ${result.usage.allowance:.4f})",
                                )
                        add("INFO", "OpenCode Go usage", str(ledger.summary()))
                    finally:
                        client.close()

            # 3) Guardian smoke query (single section, one result, bodyText check).
            guardian_key = os.environ.get("GUARDIAN_API_KEY", "").strip()
            if not guardian_key:
                add("FAIL", "Guardian smoke", "GUARDIAN_API_KEY is not set")
            elif topics is None:
                add("FAIL", "Guardian smoke", "cannot run without a valid topics map")
            else:
                try:
                    if date:
                        smoke_date = parse_iso_date(date).isoformat()
                    else:
                        smoke_date = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
                    source = GuardianSource(
                        api_key=guardian_key,
                        topics=topics,
                        news_config=cfg.news,
                        throttle_seconds=0.0,
                        max_retries=1,
                    )
                    try:
                        info = source.smoke(smoke_date)
                    finally:
                        source.close()
                    if info["ok"]:
                        add(
                            "PASS",
                            "Guardian smoke",
                            f"{smoke_date}: {info['results']} result(s), "
                            f"{info['body_chars']} body chars, title {info['title'][:60]!r}",
                        )
                    else:
                        add(
                            "FAIL",
                            "Guardian smoke",
                            f"{smoke_date}: query returned no eligible culture article with bodyText",
                        )
                except (GuardianError, ConfigError, ValueError) as exc:
                    add("FAIL", "Guardian smoke", str(exc))

    for _level, line in lines:
        typer.echo(line)
    if any(level == "FAIL" for level, _ in lines):
        raise typer.Exit(code=1)


@app.command("fetch")
def fetch(
    news_date: str = typer.Option(..., "--date", help="News publication date (YYYY-MM-DD)"),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", help="Path to release.yaml"),
    topics_path: Path = typer.Option(DEFAULT_TOPICS, "--topics", help="Path to topics.yaml"),
    data_dir: Path = typer.Option(DEFAULT_DATA_DIR, "--data-dir", help="Snapshot root directory"),
) -> None:
    """Fetch and freeze one day of Guardian news into a write-once snapshot."""
    _load_env()
    try:
        canonical = parse_iso_date(news_date).isoformat()
        cfg = load_config(config)
        topics = TopicMap.load(topics_path)
    except (ValueError, ConfigError, TopicMapError) as exc:
        typer.echo(f"ERROR  {exc}", err=True)
        raise typer.Exit(code=1)

    store = SnapshotStore(data_dir)
    if store.exists(canonical):
        try:
            store.verify(canonical)
            snapshot = store.load(canonical)
        except SnapshotError as exc:
            typer.echo(f"ERROR  existing snapshot failed verification: {exc}", err=True)
            raise typer.Exit(code=1)
        typer.echo(
            f"EXISTS {canonical} snapshot already exists (verified, write-once): "
            f"{snapshot.counts} -> {store.snapshot_path(canonical)}"
        )
        return

    try:
        api_key = require_env_key("GUARDIAN_API_KEY")
        source = GuardianSource(api_key=api_key, topics=topics, news_config=cfg.news)
        try:
            result = source.fetch_date(canonical)
        finally:
            source.close()
        snapshot = NewsSnapshot(
            schema_version=1,
            news_date=canonical,
            source="guardian",
            timezone=cfg.news.timezone,
            fetched_at=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
            topic_mapping_version=topics.version,
            articles=result.articles,
            counts=result.counts,
        )
        path = store.write(snapshot, result.raw_responses)
    except (GuardianError, SnapshotError, ConfigError, ValueError) as exc:
        typer.echo(f"ERROR  {exc}", err=True)
        raise typer.Exit(code=1)

    typer.echo(f"PASS   {canonical} snapshot written: {snapshot.counts} -> {path}")
    typer.echo(f"       raw responses: {len(result.raw_responses)} files; manifest verified")


@app.command("draft")
def draft(
    date: str = typer.Option(..., "--date", help="News date of an existing snapshot (YYYY-MM-DD)"),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", help="Path to release.yaml"),
    data_dir: Path = typer.Option(DEFAULT_DATA_DIR, "--data-dir", help="Snapshot root directory"),
    puzzle_id: str | None = typer.Option(None, "--puzzle-id", help="Puzzle id (default: draft-<date>)"),
    seed: int = typer.Option(0, "--seed", help="Deterministic seed for selection retries"),
    out: Path | None = typer.Option(
        None, "--out", help="Where to save the internal draft record (default: runs/drafts/<date>/draft.json)"
    ),
) -> None:
    """Run creator v0 on an existing news snapshot and print the draft crossword."""
    _load_env()
    try:
        canonical = parse_iso_date(date).isoformat()
        cfg = load_config(config)
        snapshot = SnapshotStore(data_dir).load(canonical)
        api_key = require_env_key("OPENCODE_API_KEY")
    except (ValueError, ConfigError, SnapshotError) as exc:
        typer.echo(f"ERROR  {exc}", err=True)
        raise typer.Exit(code=1)

    policy = default_v0_policy()
    ledger = UsageLedger(max_list_price_usd=cfg.budgets.max_list_price_usd)
    pid = puzzle_id or f"draft-{canonical}"
    try:
        with LLMClient(api_key=api_key, base_url=cfg.llm.base_url, ledger=ledger) as client:
            result = generate_puzzle(
                canonical,
                snapshot,
                client=client,
                llm_config=cfg.llm,
                policy=policy,
                puzzle_id=pid,
                seed=seed,
            )
    except (CreatorError, LLMError) as exc:
        typer.echo(f"ERROR  {exc}", err=True)
        raise typer.Exit(code=1)

    out_path = out or (Path("runs") / "drafts" / canonical / "draft.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "schema_version": 1,
        "puzzle_id": pid,
        "news_date": canonical,
        "created_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "seed": seed,
        "state_label": "v0",
        "puzzle": result.puzzle.model_dump(mode="json"),
        "words_internal": result.internal_word_dicts(),
        "plan": result.plan.as_dict(),
        "attempts": result.attempts,
        "candidate_pool_size": result.candidate_pool_size,
        "usage": ledger.summary(),
    }
    out_path.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    typer.echo(
        f"PASS   draft for {canonical}: {pid} "
        f"(attempts: {result.attempts}; candidates: {result.candidate_pool_size})"
    )
    typer.echo("Grid:")
    for row in result.puzzle.grid:
        typer.echo(f"  {row}")
    typer.echo("Clues:")
    for word in result.internal_words:
        typer.echo(
            f"  {word.id:<3} {word.answer:<9} [{word.topic}/{word.planned_basis}] {word.clue}"
        )
    typer.echo(
        f"Plan actual: topics {result.plan.actual_topic}; "
        f"body-basis {result.plan.actual_body_basis}; deviations: {len(result.plan.deviations)}"
    )
    typer.echo(f"Usage: {ledger.summary()}")
    typer.echo(f"Saved: {out_path}")


@app.command("play")
def play(
    date: str = typer.Option(..., "--date", help="News date of the draft and snapshot (YYYY-MM-DD)"),
    draft: Path | None = typer.Option(
        None, "--draft", help="Draft record JSON from `newsweave draft` (default: runs/drafts/<date>/draft.json)"
    ),
    config: Path = typer.Option(DEFAULT_CONFIG, "--config", help="Path to release.yaml"),
    data_dir: Path = typer.Option(DEFAULT_DATA_DIR, "--data-dir", help="Snapshot root directory"),
    manifest_path: Path = typer.Option(
        Path("runs/player/manifest.json"), "--manifest", help="Frozen player manifest path"
    ),
    out: Path | None = typer.Option(
        None, "--out", help="Where to write the puzzle JSON with plays (default: played.json beside the draft)"
    ),
    traces_out: Path | None = typer.Option(
        None, "--traces-out", help="Where to write per-turn play traces (default: played_traces.json beside the draft)"
    ),
) -> None:
    """Play a draft crossword with the frozen three-persona player and validate the full puzzle."""
    _load_env()
    try:
        canonical = parse_iso_date(date).isoformat()
        cfg = load_config(config)
        api_key = require_env_key("OPENCODE_API_KEY")
        snapshot = SnapshotStore(data_dir).load(canonical)
        draft_path = draft or (Path("runs") / "drafts" / canonical / "draft.json")
        if not draft_path.is_file():
            raise PlayerError(f"draft file not found: {draft_path} (run `newsweave draft --date {canonical}` first)")
        draft_data = json.loads(draft_path.read_text(encoding="utf-8"))
        core = PuzzleCore.model_validate(draft_data["puzzle"])
        if core.news_date != canonical:
            raise PlayerError(f"draft news_date {core.news_date} does not match --date {canonical}")
        manifest, created = ensure_frozen_manifest(manifest_path, cfg.llm.player)
    except (ValueError, ConfigError, SnapshotError, PlayerError, PlayerManifestError, OSError) as exc:
        typer.echo(f"ERROR  {exc}", err=True)
        raise typer.Exit(code=1)

    ledger = UsageLedger(max_list_price_usd=cfg.budgets.max_list_price_usd)
    try:
        with LLMClient(api_key=api_key, base_url=cfg.llm.base_url, ledger=ledger) as client:
            bundle = play_puzzle(core, snapshot, client=client, llm_config=cfg.llm, manifest=manifest)
    except (LLMError, PlayerChoiceError, PlayerManifestError, PlayerError, PlayerViewError) as exc:
        typer.echo(f"ERROR  {exc}", err=True)
        raise typer.Exit(code=1)

    out_path = out or (draft_path.parent / "played.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(bundle.to_spec_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    traces_path = traces_out or (out_path.parent / "played_traces.json")
    traces_payload = {**bundle.traces_dict(), "usage": ledger.summary()}
    traces_path.write_text(json.dumps(traces_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    typer.echo(f"PASS   player finished {len(bundle.plays)} personas for {canonical} (puzzle {core.puzzle_id})")
    state_word = "created and frozen" if created else "verified"
    typer.echo(f"       player manifest {state_word}: {manifest_path} (sha256 {manifest.manifest_hash})")
    for play_log in bundle.plays:
        typer.echo(
            f"  {play_log.persona:<22} solved {play_log.words_solved}/8  "
            f"gave_up={play_log.gave_up}  attempts={len(play_log.attempts)}"
        )
    typer.echo(f"Puzzle JSON: {out_path}")
    typer.echo(f"Traces: {traces_path}")
    typer.echo(f"Usage: {ledger.summary()}")

    outcome = validate_files([out_path], run_official=True, snapshot=snapshot)
    if outcome.passed:
        typer.echo("VALID  mirror rules, extra grounding/play checks and official check_puzzle.py: PASS")
        return
    typer.echo("FAIL   puzzle with plays did not pass validation", err=True)
    for report in outcome.reports:
        for error in report.errors:
            typer.echo(f"  - {error}", err=True)
    if outcome.official is not None and not outcome.official.passed:
        typer.echo(outcome.official.output.rstrip(), err=True)
    raise typer.Exit(code=1)


@app.command("validate")
def validate(
    files: list[Path] = typer.Argument(..., help="Puzzle JSON file(s) to validate"),
    snapshot_date: str | None = typer.Option(
        None, "--snapshot-date", help="Optional news date: load data/news snapshot for grounding checks"
    ),
    data_dir: Path = typer.Option(DEFAULT_DATA_DIR, "--data-dir", help="Snapshot root directory"),
) -> None:
    """Validate puzzle files with the local mirror rules and the official check_puzzle.py."""
    _load_env()
    snapshot: NewsSnapshot | None = None
    if snapshot_date:
        try:
            store = SnapshotStore(data_dir)
            snapshot = store.load(snapshot_date)
        except SnapshotError as exc:
            typer.echo(f"ERROR  could not load snapshot {snapshot_date}: {exc}", err=True)
            raise typer.Exit(code=1)

    outcome = validate_files(files, run_official=True, snapshot=snapshot)
    for report in outcome.reports:
        if report.passed:
            typer.echo(f"PASS   {report.path}")
            continue
        typer.echo(f"FAIL   {report.path}")
        for error in report.errors:
            typer.echo(f"  - {error}")
        if report.official_passed is False and not report.errors:
            typer.echo("  - official check_puzzle.py reported failure")
    if outcome.official is not None and not outcome.official.passed:
        typer.echo("--- official check_puzzle.py output ---")
        typer.echo(outcome.official.output.rstrip())
    if not outcome.passed:
        raise typer.Exit(code=1)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
