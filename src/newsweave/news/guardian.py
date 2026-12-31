"""The Guardian Open Platform news source adapter.

Fetches one day's articles by publication date from Guardian's Content API, filters them to
eligible full-text articles, maps sections to NewsWeave topics and selects a balanced daily
snapshot (up to ``max_articles_per_topic`` per topic).
"""

from __future__ import annotations

import hashlib
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Self
from zoneinfo import ZoneInfo

import httpx

from .. import DEFAULT_USER_AGENT, GUARDIAN_BASE_URL
from ..config import TOPICS, NewsConfig, parse_iso_date
from ..schemas import Article, Topic
from .base import FetchResult, RawResponse
from .topics import TopicMap

_WS_RE = re.compile(r"\s+")


class GuardianError(RuntimeError):
    """Base class for Guardian adapter errors."""


class GuardianAPIError(GuardianError):
    def __init__(self, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class GuardianInsufficientArticlesError(GuardianError):
    """Raised when a date does not meet the configured per-topic minimum article counts."""

    def __init__(self, news_date: str, counts: dict[str, int], minimums: dict[str, int]):
        self.news_date = news_date
        self.counts = dict(counts)
        self.minimums = dict(minimums)
        deficits = {
            topic: f"{counts.get(topic, 0)}/{minimums[topic]}"
            for topic in TOPICS
            if counts.get(topic, 0) < minimums[topic]
        }
        detail = ", ".join(f"{topic} {value}" for topic, value in deficits.items())
        super().__init__(
            f"not enough eligible Guardian articles for {news_date}: {detail} "
            "(counts/minimums). Check the date or adjust the minimums/config."
        )


def _clean_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _WS_RE.sub(" ", value.replace("\xa0", " ")).strip()


def _parse_published_at(raw: Any, tz: ZoneInfo) -> tuple[str, str] | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip())
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt_utc = dt.astimezone(UTC)
    published_at = f"{dt_utc:%Y-%m-%dT%H:%M:%S}Z"
    published_date = dt.astimezone(tz).date().isoformat()
    return published_at, published_date


class GuardianSource:
    """Date-addressable Guardian news source."""

    def __init__(
        self,
        *,
        api_key: str,
        topics: TopicMap,
        news_config: NewsConfig,
        client: httpx.Client | None = None,
        base_url: str = GUARDIAN_BASE_URL,
        throttle_seconds: float = 1.05,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        sleep_fn: Callable[[float], None] = time.sleep,
        timeout: float = 30.0,
        user_agent: str = DEFAULT_USER_AGENT,
    ):
        if not api_key or not api_key.strip():
            raise GuardianAPIError("GUARDIAN_API_KEY is not set. Add it to .env (see .env.example).")
        self._api_key = api_key.strip()
        self.topics = topics
        self.news_config = news_config
        self.base_url = base_url.rstrip("/")
        self._throttle = max(0.0, float(throttle_seconds))
        self._max_retries = max(0, int(max_retries))
        self._backoff_base = max(0.0, float(backoff_base))
        self._sleep = sleep_fn
        self._user_agent = user_agent
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=timeout, headers={"User-Agent": user_agent})

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def _request_section(self, section: str, news_date: str) -> tuple[list[dict[str, Any]], str]:
        params = {
            "api-key": self._api_key,
            "from-date": news_date,
            "to-date": news_date,
            "page-size": self.news_config.guardian_page_size,
            "page": 1,
            "order-by": "newest",
            "section": section,
            "show-fields": "headline,bodyText,byline,trailText",
        }
        failures = 0
        for _ in range(self._max_retries + 1):
            try:
                response = self._client.get(
                    f"{self.base_url}/search",
                    params=params,
                    headers={"User-Agent": self._user_agent},
                )
            except httpx.HTTPError as exc:
                failures += 1
                if failures <= self._max_retries:
                    self._sleep(self._backoff_base * (2 ** (failures - 1)))
                    continue
                raise GuardianAPIError(f"Guardian request failed for section {section!r}: {exc}") from exc

            if response.status_code == 429 or response.status_code >= 500:
                failures += 1
                if failures <= self._max_retries:
                    try:
                        retry_after = float(response.headers.get("Retry-After", ""))
                    except ValueError:
                        retry_after = self._backoff_base * (2 ** (failures - 1))
                    self._sleep(min(retry_after, 30.0))
                    continue
                raise GuardianAPIError(
                    f"Guardian API returned HTTP {response.status_code} for section {section!r}",
                    status_code=response.status_code,
                )

            if response.status_code >= 400:
                hint = ""
                if response.status_code in (401, 403):
                    hint = " Check GUARDIAN_API_KEY in .env (a free developer key is required)."
                raise GuardianAPIError(
                    f"Guardian API returned HTTP {response.status_code} for section {section!r}.{hint}",
                    status_code=response.status_code,
                )

            try:
                payload = response.json()
            except ValueError as exc:
                raise GuardianAPIError(
                    f"Guardian API returned non-JSON content for section {section!r}"
                ) from exc

            inner = payload.get("response") if isinstance(payload, dict) else None
            if not isinstance(inner, dict):
                raise GuardianAPIError("Guardian API response has an unexpected shape")
            if inner.get("status") != "ok":
                message = inner.get("message") or payload.get("message") or "unknown API error"
                raise GuardianAPIError(f"Guardian API error for section {section!r}: {message}")
            results = inner.get("results")
            if not isinstance(results, list):
                raise GuardianAPIError("Guardian API response has no results list")
            return results, response.text

        raise GuardianAPIError(f"Guardian request for section {section!r} exhausted retries")

    def _article_from_item(
        self, item: dict[str, Any], *, queried_section: str, news_date: str, tz: ZoneInfo
    ) -> Article | None:
        fields = item.get("fields") if isinstance(item.get("fields"), dict) else {}
        section_id = str(item.get("sectionId") or queried_section).strip().lower() or queried_section
        title = _clean_text(item.get("webTitle") or fields.get("headline"))
        url = str(item.get("webUrl") or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            return None

        parsed = _parse_published_at(item.get("webPublicationDate"), tz)
        if parsed is None:
            return None
        published_at, published_date = parsed
        if published_date != news_date:
            return None

        body_full = _clean_text(fields.get("bodyText"))
        words = body_full.split()
        if len(words) < self.news_config.min_body_words:
            return None

        raw_id = item.get("id") or item.get("webUrl") or url
        article_id = f"guardian:{raw_id}"
        topic: Topic = self.topics.topic_for_section(section_id)  # type: ignore[assignment]
        return Article(
            article_id=article_id,
            title=title,
            url=url,
            published_at=published_at,
            published_date=published_date,
            section_id=section_id,
            topic=topic,
            body_text=body_full[: self.news_config.body_char_limit].rstrip(),
            word_count=len(words),
            body_sha256=hashlib.sha256(body_full.encode("utf-8")).hexdigest(),
        )

    def smoke(self, news_date: str) -> dict[str, Any]:
        """One tiny query proving the key works and bodyText is available."""
        canonical_date = parse_iso_date(news_date).isoformat()
        results, raw_text = self._request_section("culture", canonical_date)
        first = results[0] if results and isinstance(results[0], dict) else {}
        fields = first.get("fields") if isinstance(first.get("fields"), dict) else {}
        body = _clean_text(fields.get("bodyText"))
        return {
            "ok": bool(results and body),
            "date": canonical_date,
            "section": "culture",
            "results": len(results),
            "title": _clean_text(first.get("webTitle")),
            "body_chars": len(body),
            "raw_bytes": len(raw_text.encode("utf-8")),
        }

    def fetch_date(self, news_date: str) -> FetchResult:
        """Fetch one date's news and select a balanced snapshot (write nothing yet)."""
        canonical_date = parse_iso_date(news_date).isoformat()
        tz = ZoneInfo(self.news_config.timezone)

        raw_responses: list[RawResponse] = []
        by_topic: dict[str, dict[str, Article]] = {topic: {} for topic in TOPICS}
        queries = self.topics.all_section_queries()
        for index, (_expected_topic, section) in enumerate(queries, start=1):
            if index > 1 and self._throttle:
                self._sleep(self._throttle)
            results, raw_text = self._request_section(section, canonical_date)
            raw_responses.append(RawResponse(name=f"{index:03d}_{section}.json", content=raw_text))
            for item in results:
                if not isinstance(item, dict):
                    continue
                article = self._article_from_item(
                    item, queried_section=section, news_date=canonical_date, tz=tz
                )
                if article is None:
                    continue
                # First occurrence wins; dedupe by article id (and URL) across queries.
                bucket = by_topic[article.topic]
                if article.article_id in bucket:
                    continue
                if any(existing.url == article.url for existing in bucket.values()):
                    continue
                bucket[article.article_id] = article

        selected: list[Article] = []
        counts: dict[str, int] = {}
        for topic in TOPICS:
            ranked = sorted(
                by_topic[topic].values(),
                key=lambda a: (a.published_at, a.url),
                reverse=True,
            )
            chosen = ranked[: self.news_config.max_articles_per_topic]
            counts[topic] = len(chosen)
            selected.extend(chosen)

        minimums = self.news_config.min_articles_per_topic
        if any(counts.get(topic, 0) < minimums[topic] for topic in TOPICS):
            raise GuardianInsufficientArticlesError(canonical_date, counts, minimums)

        return FetchResult(articles=selected, raw_responses=raw_responses, counts=counts)
