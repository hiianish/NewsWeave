"""Guardian section -> NewsWeave topic mapping."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from ..config import TOPICS

DEFAULT_TOPICS_PATH = Path("configs/topics.yaml")
REQUIRED_SPECIALIST_TOPICS = ("sports", "entertainment", "current_affairs")


class TopicMapError(ValueError):
    """Raised when the topic mapping file is missing or malformed."""


@dataclass(frozen=True)
class TopicMap:
    version: int
    default_topic: str
    sections_by_topic: dict[str, tuple[str, ...]]
    section_to_topic: dict[str, str]

    @classmethod
    def load(cls, path: str | Path = DEFAULT_TOPICS_PATH) -> TopicMap:
        mapping_path = Path(path)
        if not mapping_path.is_file():
            raise TopicMapError(f"topic mapping file not found: {mapping_path}")
        try:
            raw = yaml.safe_load(mapping_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise TopicMapError(f"could not parse YAML in {mapping_path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise TopicMapError(f"{mapping_path} must contain a YAML mapping")
        version = raw.get("version", 1)
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise TopicMapError("topic mapping `version` must be a positive integer")
        default_topic = raw.get("default_topic", "other")
        if default_topic not in TOPICS:
            raise TopicMapError(f"default_topic must be one of {', '.join(TOPICS)}")
        topics_raw = raw.get("topics")
        if not isinstance(topics_raw, dict):
            raise TopicMapError("topic mapping must contain a `topics` mapping")

        sections_by_topic: dict[str, tuple[str, ...]] = {}
        section_to_topic: dict[str, str] = {}
        for topic, sections in topics_raw.items():
            if topic not in TOPICS:
                raise TopicMapError(f"unknown topic {topic!r}; allowed: {', '.join(TOPICS)}")
            if sections is None:
                sections = []
            if not isinstance(sections, list):
                raise TopicMapError(f"topics.{topic} must be a list of section ids")
            cleaned: list[str] = []
            for section in sections:
                if not isinstance(section, str) or not section.strip():
                    raise TopicMapError(f"topics.{topic} contains an invalid section id")
                slug = section.strip().lower()
                if slug in section_to_topic:
                    raise TopicMapError(
                        f"section {slug!r} appears under both {section_to_topic[slug]!r} and {topic!r}"
                    )
                section_to_topic[slug] = topic
                cleaned.append(slug)
            sections_by_topic[topic] = tuple(cleaned)

        for required in REQUIRED_SPECIALIST_TOPICS:
            if required not in sections_by_topic or not sections_by_topic[required]:
                raise TopicMapError(f"topic mapping must define at least one section for {required!r}")

        for topic in TOPICS:
            sections_by_topic.setdefault(topic, ())

        return cls(
            version=version,
            default_topic=default_topic,
            sections_by_topic={t: sections_by_topic[t] for t in TOPICS},
            section_to_topic=section_to_topic,
        )

    def topic_for_section(self, section_id: str | None) -> str:
        if not section_id:
            return self.default_topic
        return self.section_to_topic.get(section_id.strip().lower(), self.default_topic)

    def all_section_queries(self) -> list[tuple[str, str]]:
        """Return (expected_topic, section_id) pairs in deterministic order."""
        queries: list[tuple[str, str]] = []
        for topic in TOPICS:
            for section in self.sections_by_topic[topic]:
                queries.append((topic, section))
        return queries
