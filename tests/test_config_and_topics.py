from __future__ import annotations

import copy
from pathlib import Path

import pytest
import yaml

from newsweave.config import (
    ConfigError,
    DatesConfig,
    load_config,
)
from newsweave.news.topics import TopicMap, TopicMapError

ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "configs" / "release.yaml"
TOPICS = ROOT / "configs" / "topics.yaml"


def raw_release() -> dict:
    return yaml.safe_load(RELEASE.read_text(encoding="utf-8"))


def write_yaml(tmp_path: Path, data: dict, name: str = "release.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def test_committed_release_config_is_valid():
    cfg = load_config(RELEASE)
    assert len(cfg.dates.loop) == 5
    assert len(cfg.dates.final) == 3
    assert cfg.llm.provider == "opencode-go"
    assert cfg.llm.distinct_models() == ["deepseek-v4.1-flash", "claude-haiku-5-5"]
    assert cfg.budgets.max_list_price_usd == 20.0
    assert cfg.news.source == "guardian"


@pytest.fixture()
def tmp_cfg(tmp_path):
    def _write(mutator):
        raw = copy.deepcopy(raw_release())
        mutator(raw)
        return write_yaml(tmp_path, raw)

    return _write


@pytest.mark.parametrize(
    "mutator",
    [
        lambda r: r["dates"].__setitem__("loop", r["dates"]["loop"][:4]),
        lambda r: r["dates"].__setitem__("final", r["dates"]["final"][:2]),
        lambda r: r["dates"].__setitem__("loop", ["2027-01-01", "2027-01-03", "2027-01-02", "2027-01-04", "2027-01-05"]),
        lambda r: r["dates"].__setitem__("loop", ["2027-01-01", "2027-01-02", "2027-01-03", "2027-01-04", "2027-01-04"]),
        lambda r: r["dates"].__setitem__("final", ["2027-01-09", "2027-01-10", "2027-01-11"]),
        lambda r: r["dates"].__setitem__("final", ["2027-01-05", "2027-01-09", "2027-01-10"]),
        lambda r: r["dates"].__setitem__("final", ["2027-01-08", "2027-01-10", "2027-01-10"]),
        lambda r: r["dates"].__setitem__("release_date", "2027-01-12"),
        lambda r: r["llm"]["judge"].__setitem__("temperature", 0.0),
        lambda r: r["llm"]["player"].__setitem__("temperature", 0.0),
        lambda r: r["llm"]["creator"].__setitem__("effort", "medium"),
        lambda r: r["llm"]["creator"].__setitem__("bogus", 1),
        lambda r: r["news"]["min_articles_per_topic"].pop("other"),
        lambda r: r["news"].__setitem__("timezone", "Mars/Olympus"),
        lambda r: r["budgets"].__setitem__("max_list_price_usd", 0),
        lambda r: r["llm"].__setitem__("provider", "openai"),
    ],
)
def test_invalid_configs_fail(tmp_cfg, mutator):
    with pytest.raises(ConfigError):
        load_config(tmp_cfg(mutator))


def test_dates_accept_example_shifted_plan():
    plan = DatesConfig(
        release_date="2026-12-31",
        loop=["2026-12-23", "2026-12-24", "2026-12-25", "2026-12-26", "2026-12-27"],
        final=["2026-12-28", "2026-12-29", "2026-12-30"],
    )
    assert plan.final[-1].isoformat() == "2026-12-30"
    assert len(plan.date_plan_hash()) == 64


def test_topic_map_committed_file():
    tm = TopicMap.load(TOPICS)
    assert tm.topic_for_section("film") == "entertainment"
    assert tm.topic_for_section("music") == "entertainment"
    assert tm.topic_for_section("football") == "sports"
    assert tm.topic_for_section("cricket") == "sports"
    assert tm.topic_for_section("politics") == "current_affairs"
    assert tm.topic_for_section("technology") == "current_affairs"
    assert tm.topic_for_section("world") == "other"
    assert tm.topic_for_section("some-unknown-section") == "other"
    assert tm.topic_for_section(None) == "other"
    queries = tm.all_section_queries()
    assert len(queries) == len(tm.section_to_topic)
    assert queries[0][0] == "sports"


def test_topic_map_duplicate_section_rejected(tmp_path):
    path = tmp_path / "topics.yaml"
    path.write_text(
        "version: 1\n"
        "default_topic: other\n"
        "topics:\n"
        "  sports: [sport, film]\n"
        "  entertainment: [film]\n"
        "  current_affairs: [politics]\n",
        encoding="utf-8",
    )
    with pytest.raises(TopicMapError):
        TopicMap.load(path)


def test_topic_map_missing_specialist_rejected(tmp_path):
    path = tmp_path / "topics.yaml"
    path.write_text(
        "version: 1\n"
        "default_topic: other\n"
        "topics:\n"
        "  sports: [sport]\n"
        "  entertainment: [film]\n",
        encoding="utf-8",
    )
    with pytest.raises(TopicMapError):
        TopicMap.load(path)
