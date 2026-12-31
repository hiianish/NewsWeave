from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from newsweave.schemas import Article, NewsSnapshot

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATH = ROOT / "sample_puzzle.json"


def load_sample() -> dict:
    return copy.deepcopy(json.loads(SAMPLE_PATH.read_text(encoding="utf-8")))


def build_sample_snapshot(sample: dict | None = None) -> NewsSnapshot:
    """Create a synthetic NewsSnapshot whose articles match the sample puzzle's sources."""
    sample = sample or load_sample()
    section_by_topic = {"sports": "football", "entertainment": "film", "current_affairs": "politics", "other": "world"}
    articles: list[Article] = []
    counts = {"sports": 0, "entertainment": 0, "current_affairs": 0, "other": 0}
    seen_urls: set[str] = set()
    for word in sample["words"]:
        url = word["source"]["url"]
        if url in seen_urls:
            continue
        seen_urls.add(url)
        topic = word["topic"]
        body = f"{word['source']['title']}. Full report for {word['answer']} with enough words for a fixture article."
        articles.append(
            Article(
                article_id=f"fixture:{len(articles) + 1}",
                title=word["source"]["title"],
                url=url,
                published_at=f"{sample['news_date']}T12:00:00Z",
                published_date=sample["news_date"],
                section_id=section_by_topic[topic],
                topic=topic,
                body_text=body,
                word_count=len(body.split()),
                body_sha256=hashlib.sha256(body.encode("utf-8")).hexdigest(),
            )
        )
        counts[topic] += 1
    return NewsSnapshot(
        schema_version=1,
        news_date=sample["news_date"],
        source="guardian",
        timezone="UTC",
        fetched_at=f"{sample['news_date']}T18:00:00Z",
        topic_mapping_version=1,
        articles=articles,
        counts=counts,
    )


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests must never read the developer's real .env or API keys."""
    monkeypatch.setenv("NEWSWEAVE_SKIP_DOTENV", "1")
    monkeypatch.delenv("GUARDIAN_API_KEY", raising=False)
    monkeypatch.delenv("OPENCODE_API_KEY", raising=False)


@pytest.fixture()
def sample_data() -> dict:
    return load_sample()


@pytest.fixture()
def sample_snapshot() -> NewsSnapshot:
    return build_sample_snapshot()
