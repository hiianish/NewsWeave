"""NewsWeave command line interface."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import typer
from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict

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
from .schemas import NewsSnapshot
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


class SmokeReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ok: bool
    note: str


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
                                        {
                                            "role": "system",
                                            "content": (
                                                "You are a connectivity smoke test for NewsWeave. "
                                                'Reply with a JSON object {"ok": true, "note": "ready"}.'
                                            ),
                                        },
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
