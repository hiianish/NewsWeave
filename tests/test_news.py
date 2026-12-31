from __future__ import annotations

import hashlib
import json

import httpx
import pytest

from newsweave.config import TOPICS, NewsConfig
from newsweave.news.guardian import (
    GuardianAPIError,
    GuardianInsufficientArticlesError,
    GuardianSource,
)
from newsweave.news.snapshot import (
    SnapshotExistsError,
    SnapshotIntegrityError,
    SnapshotStore,
    canonical_json_bytes,
    sha256_hex,
)
from newsweave.news.topics import TopicMap
from newsweave.schemas import NewsSnapshot

TOPICS_YAML = """\
version: 1
default_topic: other
topics:
  sports: [sport, football]
  entertainment: [film]
  current_affairs: [politics, technology]
  other: [world]
"""


@pytest.fixture()
def topics(tmp_path) -> TopicMap:
    path = tmp_path / "topics.yaml"
    path.write_text(TOPICS_YAML, encoding="utf-8")
    return TopicMap.load(path)


def make_config(**overrides) -> NewsConfig:
    data = {
        "source": "guardian",
        "timezone": "UTC",
        "min_articles_per_topic": {"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 1},
        "max_articles_per_topic": 2,
        "min_body_words": 5,
        "body_char_limit": 200,
        "guardian_page_size": 10,
    }
    data.update(overrides)
    return NewsConfig.model_validate(data)


def make_item(
    item_id: str,
    section: str,
    title: str,
    published_at: str,
    *,
    body_words: int = 12,
    extra_body: str = "",
) -> dict:
    body = " ".join(f"newsword{i}" for i in range(body_words))
    if extra_body:
        body = f"{extra_body} {body}"
    return {
        "id": f"{section}/{item_id}",
        "sectionId": section,
        "webTitle": title,
        "webUrl": f"https://www.theguardian.com/{section}/{item_id}",
        "webPublicationDate": published_at,
        "fields": {"headline": title, "bodyText": body},
    }


def make_handler(results_by_section: dict[str, list[dict]], recorder: list[httpx.Request] | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if recorder is not None:
            recorder.append(request)
        section = request.url.params.get("section", "")
        return httpx.Response(
            200,
            json={"response": {"status": "ok", "results": results_by_section.get(section, [])}},
        )

    return handler


def make_source(topics: TopicMap, cfg: NewsConfig, handler, **kwargs) -> GuardianSource:
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return GuardianSource(
        api_key="test-key",
        topics=topics,
        news_config=cfg,
        client=client,
        throttle_seconds=0.0,
        sleep_fn=lambda _: None,
        backoff_base=0.0,
        **kwargs,
    )


def default_results() -> dict[str, list[dict]]:
    return {
        "sport": [
            make_item("a1", "sport", "Morning sport story", "2026-12-30T10:00:00Z"),
            make_item("a2", "sport", "Evening sport story", "2026-12-30T12:00:00Z"),
            make_item("a3", "sport", "Early sport story", "2026-12-30T08:00:00Z"),
            make_item("short", "sport", "Too short", "2026-12-30T11:00:00Z", body_words=1),
            make_item("old", "sport", "Yesterday's sport", "2026-12-29T12:00:00Z"),
        ],
        "football": [
            # duplicate of an item already returned under `sport` must be ignored
            make_item("a2", "sport", "Evening sport story", "2026-12-30T12:00:00Z"),
        ],
        "film": [make_item("f1", "film", "Film story", "2026-12-30T09:00:00Z")],
        "politics": [make_item("p1", "politics", "Politics story", "2026-12-30T09:30:00Z")],
        "technology": [],
        "world": [make_item("w1", "world", "World story", "2026-12-30T07:00:00Z")],
    }


def test_guardian_fetch_filters_selects_and_dedupes(topics):
    requests: list[httpx.Request] = []
    source = make_source(topics, make_config(), make_handler(default_results(), requests))
    result = source.fetch_date("2026-12-30")

    assert result.counts == {"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 1}
    sports = [a for a in result.articles if a.topic == "sports"]
    assert [a.article_id for a in sports] == ["guardian:sport/a2", "guardian:sport/a1"]
    assert all(a.published_date == "2026-12-30" for a in result.articles)
    assert all(a.topic in TOPICS for a in result.articles)
    assert [r.name for r in result.raw_responses] == [
        "001_sport.json",
        "002_football.json",
        "003_film.json",
        "004_politics.json",
        "005_technology.json",
        "006_world.json",
    ]
    assert len(requests) == 6
    first_params = requests[0].url.params
    assert first_params["from-date"] == "2026-12-30"
    assert first_params["to-date"] == "2026-12-30"
    assert first_params["section"] == "sport"
    assert "bodyText" in first_params["show-fields"]

    a2 = next(a for a in result.articles if a.article_id == "guardian:sport/a2")
    assert a2.title == "Evening sport story"
    assert a2.published_at == "2026-12-30T12:00:00.000000Z" or a2.published_at == "2026-12-30T12:00:00Z"
    assert a2.section_id == "sport"
    assert a2.word_count == 12
    assert len(a2.body_text) <= 200
    expected_full = " ".join(f"newsword{i}" for i in range(12))
    assert a2.body_sha256 == hashlib.sha256(expected_full.encode("utf-8")).hexdigest()


def test_guardian_timezone_boundary(topics):
    cfg = make_config(
        timezone="Asia/Kolkata",
        min_articles_per_topic={"sports": 1, "entertainment": 1, "current_affairs": 1, "other": 1},
        max_articles_per_topic=1,
    )
    results = {
        "sport": [
            make_item("late", "sport", "Late UTC sport", "2026-12-29T20:00:00Z"),  # 30 Dec 01:30 IST
            make_item("next", "sport", "Next day IST sport", "2026-12-30T20:00:00Z"),  # 31 Dec 01:30 IST
        ],
        "film": [make_item("f1", "film", "Film", "2026-12-30T10:00:00Z")],
        "politics": [make_item("p1", "politics", "Politics", "2026-12-30T10:00:00Z")],
        "world": [make_item("w1", "world", "World", "2026-12-30T10:00:00Z")],
    }
    source = make_source(topics, cfg, make_handler(results))
    result = source.fetch_date("2026-12-30")
    sports = [a for a in result.articles if a.topic == "sports"]
    assert [a.article_id for a in sports] == ["guardian:sport/late"]


def test_guardian_insufficient_articles_error(topics):
    cfg = make_config(
        min_articles_per_topic={"sports": 4, "entertainment": 1, "current_affairs": 1, "other": 1},
        max_articles_per_topic=4,
    )
    source = make_source(topics, cfg, make_handler(default_results()))
    with pytest.raises(GuardianInsufficientArticlesError) as exc_info:
        source.fetch_date("2026-12-30")
    err = exc_info.value
    assert err.counts["sports"] == 3  # three eligible sport items on the day
    assert err.minimums["sports"] == 4
    assert "sports 3/4" in str(err)


def test_guardian_401_is_not_retried_and_explains_key():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(401, json={"response": {"status": "error", "message": "Invalid API key"}})

    topics = TopicMap(
        version=1,
        default_topic="other",
        sections_by_topic={"sports": ("sport",), "entertainment": ("film",), "current_affairs": ("politics",), "other": ("world",)},
        section_to_topic={"sport": "sports", "film": "entertainment", "politics": "current_affairs", "world": "other"},
    )
    source = make_source(topics, make_config(), handler)
    with pytest.raises(GuardianAPIError) as exc_info:
        source.fetch_date("2026-12-30")
    assert exc_info.value.status_code == 401
    assert "GUARDIAN_API_KEY" in str(exc_info.value)
    assert calls["n"] == 1


def test_snapshot_store_roundtrip_and_integrity(tmp_path, topics):
    source = make_source(topics, make_config(), make_handler(default_results()))
    result = source.fetch_date("2026-12-30")
    snapshot = NewsSnapshot(
        schema_version=1,
        news_date="2026-12-30",
        source="guardian",
        timezone="UTC",
        fetched_at="2026-12-30T18:00:00Z",
        topic_mapping_version=topics.version,
        articles=result.articles,
        counts=result.counts,
    )
    store = SnapshotStore(tmp_path / "news")
    assert not store.exists("2026-12-30")
    date_dir = store.write(snapshot, result.raw_responses)
    assert date_dir == tmp_path / "news" / "2026-12-30"
    assert store.exists("2026-12-30")
    assert (store.raw_dir("2026-12-30") / "001_sport.json").is_file()

    manifest = store.verify("2026-12-30")
    loaded = store.load("2026-12-30")
    assert loaded == snapshot
    assert manifest.counts == snapshot.counts
    assert manifest.article_count == 5
    assert manifest.snapshot_sha256 == sha256_hex(canonical_json_bytes(snapshot.model_dump(mode="json")))
    assert len(manifest.raw_files) == 6

    with pytest.raises(SnapshotExistsError):
        store.write(snapshot, result.raw_responses)

    # Tamper with the snapshot content -> integrity error
    snapshot_file = store.snapshot_path("2026-12-30")
    tampered = json.loads(snapshot_file.read_text(encoding="utf-8"))
    tampered["articles"][0]["title"] = "Tampered title"
    snapshot_file.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(SnapshotIntegrityError):
        store.verify("2026-12-30")

    # Restore and tamper with a raw response -> integrity error
    store2 = SnapshotStore(tmp_path / "news2")
    store2.write(snapshot, result.raw_responses)
    raw_file = store2.raw_dir("2026-12-30") / "001_sport.json"
    raw_file.write_text(raw_file.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(SnapshotIntegrityError):
        store2.verify("2026-12-30")


def test_guardian_smoke(topics):
    results = {"culture": [make_item("c1", "culture", "Culture story", "2026-12-30T10:00:00Z")]}
    source = make_source(topics, make_config(), make_handler(results))
    info = source.smoke("2026-12-30")
    assert info["ok"] is True
    assert info["results"] == 1
    assert info["body_chars"] > 0
