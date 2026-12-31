"""News snapshot contracts: articles, snapshots and manifests."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .common import TOPIC_ORDER, Topic, validate_canonical_date


class Article(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    url: str = Field(pattern=r"^https?://")
    published_at: str = Field(min_length=1)
    published_date: str
    section_id: str = Field(min_length=1)
    topic: Topic
    body_text: str
    word_count: int = Field(ge=0)
    body_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("published_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return validate_canonical_date(value)


class NewsSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    news_date: str
    source: str = "guardian"
    timezone: str = "UTC"
    fetched_at: str
    topic_mapping_version: int = 1
    articles: list[Article]
    counts: dict[str, int]

    @field_validator("news_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return validate_canonical_date(value)

    @model_validator(mode="after")
    def _counts_and_dates(self) -> NewsSnapshot:
        actual = {topic: 0 for topic in TOPIC_ORDER}
        for article in self.articles:
            if article.published_date != self.news_date:
                raise ValueError(
                    f"article {article.article_id} published_date ({article.published_date}) "
                    f"does not match snapshot news_date ({self.news_date})"
                )
            actual[article.topic] += 1
        if self.counts != actual:
            raise ValueError(f"snapshot counts {self.counts} do not match actual {actual}")
        ids = [a.article_id for a in self.articles]
        if len(set(ids)) != len(ids):
            raise ValueError("article ids must be unique within a snapshot")
        return self


class RawFileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    bytes: int = Field(ge=0)


class SnapshotManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    news_date: str
    source: str
    fetched_at: str
    timezone: str
    topic_mapping_version: int
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    counts: dict[str, int]
    article_count: int = Field(ge=0)
    raw_files: list[RawFileEntry] = Field(default_factory=list)

    @field_validator("news_date")
    @classmethod
    def _date_format(cls, value: str) -> str:
        return validate_canonical_date(value)
