"""Interfaces shared by news source adapters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from ..schemas import Article


@dataclass(frozen=True)
class RawResponse:
    """One raw API response saved alongside a snapshot for provenance."""

    name: str
    content: str


@dataclass
class FetchResult:
    articles: list[Article]
    raw_responses: list[RawResponse] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)


class NewsSource(Protocol):
    def fetch_date(self, news_date: str) -> FetchResult:
        """Fetch, filter and select eligible articles for one calendar date."""
        ...
