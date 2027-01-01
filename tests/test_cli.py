from __future__ import annotations

import copy
import json

from conftest import SAMPLE_PATH, build_sample_snapshot
from typer.testing import CliRunner

from newsweave import __version__
from newsweave.cli import app
from newsweave.news.snapshot import SnapshotStore

ROOT = SAMPLE_PATH.parent
CONFIG = ROOT / "configs" / "release.yaml"
TOPICS = ROOT / "configs" / "topics.yaml"
runner = CliRunner()


def full_output(result) -> str:
    return (result.output or "") + (getattr(result, "stderr", "") or "")


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in full_output(result)


def test_validate_sample_passes():
    result = runner.invoke(app, ["validate", str(SAMPLE_PATH)])
    assert result.exit_code == 0, full_output(result)
    out = full_output(result)
    assert "PASS" in out
    assert "sample_puzzle.json" in out


def test_validate_invalid_fails(tmp_path, sample_data):
    bad = copy.deepcopy(sample_data)
    bad["words"][0]["clue"] = "A trailer appears here"
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad), encoding="utf-8")
    result = runner.invoke(app, ["validate", str(path)])
    assert result.exit_code != 0
    out = full_output(result)
    assert "FAIL" in out
    assert "clue contains the answer" in out


def test_doctor_offline_passes(monkeypatch):
    monkeypatch.delenv("GUARDIAN_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)
    result = runner.invoke(
        app, ["doctor", "--config", str(CONFIG), "--topics", str(TOPICS)]
    )
    out = full_output(result)
    assert result.exit_code == 0, out
    assert "PASS   config" in out
    assert "PASS   topics" in out
    assert "PASS   checker parity" in out
    assert "INFO   env GUARDIAN_API_KEY" in out


def test_doctor_invalid_config_fails(tmp_path):
    bad = tmp_path / "release.yaml"
    bad.write_text("run_id: x\n", encoding="utf-8")
    result = runner.invoke(app, ["doctor", "--config", str(bad), "--topics", str(TOPICS)])
    assert result.exit_code != 0
    assert "FAIL   config" in full_output(result)


def test_fetch_missing_guardian_key_fails(tmp_path, monkeypatch):
    monkeypatch.delenv("GUARDIAN_API_KEY", raising=False)
    result = runner.invoke(
        app,
        [
            "fetch",
            "--date",
            "2026-12-30",
            "--config",
            str(CONFIG),
            "--topics",
            str(TOPICS),
            "--data-dir",
            str(tmp_path / "news"),
        ],
    )
    assert result.exit_code != 0
    assert "GUARDIAN_API_KEY" in full_output(result)
    assert not (tmp_path / "news" / "2026-12-30").exists()


def test_fetch_existing_snapshot_is_verified_and_not_refetched(tmp_path, monkeypatch):
    snapshot = build_sample_snapshot()
    store = SnapshotStore(tmp_path / "news")
    store.write(snapshot, [])
    monkeypatch.delenv("GUARDIAN_API_KEY", raising=False)
    result = runner.invoke(
        app,
        [
            "fetch",
            "--date",
            snapshot.news_date,
            "--config",
            str(CONFIG),
            "--topics",
            str(TOPICS),
            "--data-dir",
            str(tmp_path / "news"),
        ],
    )
    out = full_output(result)
    assert result.exit_code == 0, out
    assert "EXISTS" in out
    assert "write-once" in out


def test_draft_missing_snapshot_fails(tmp_path):
    result = runner.invoke(
        app,
        [
            "draft",
            "--date",
            "2026-12-30",
            "--config",
            str(CONFIG),
            "--data-dir",
            str(tmp_path / "news"),
        ],
    )
    assert result.exit_code != 0
    assert "no snapshot" in full_output(result).lower()


def test_draft_missing_api_key_fails(tmp_path, sample_snapshot):
    store = SnapshotStore(tmp_path / "news")
    store.write(sample_snapshot, [])
    result = runner.invoke(
        app,
        [
            "draft",
            "--date",
            sample_snapshot.news_date,
            "--config",
            str(CONFIG),
            "--data-dir",
            str(tmp_path / "news"),
            "--out",
            str(tmp_path / "draft.json"),
        ],
    )
    assert result.exit_code != 0
    assert "OPENCODE_API_KEY" in full_output(result)


def test_play_missing_draft_fails(tmp_path, sample_snapshot, monkeypatch):
    store = SnapshotStore(tmp_path / "news")
    store.write(sample_snapshot, [])
    monkeypatch.setenv("OPENCODE_API_KEY", "test-key")
    result = runner.invoke(
        app,
        [
            "play",
            "--date",
            sample_snapshot.news_date,
            "--config",
            str(CONFIG),
            "--data-dir",
            str(tmp_path / "news"),
            "--draft",
            str(tmp_path / "missing-draft.json"),
            "--manifest",
            str(tmp_path / "manifest.json"),
        ],
    )
    assert result.exit_code != 0
    assert "draft file not found" in full_output(result)


def test_validate_with_snapshot_date(tmp_path, sample_snapshot):
    store = SnapshotStore(tmp_path / "news")
    store.write(sample_snapshot, [])
    result = runner.invoke(
        app,
        [
            "validate",
            str(SAMPLE_PATH),
            "--snapshot-date",
            sample_snapshot.news_date,
            "--data-dir",
            str(tmp_path / "news"),
        ],
    )
    out = full_output(result)
    assert result.exit_code == 0, out
    assert "PASS" in out
