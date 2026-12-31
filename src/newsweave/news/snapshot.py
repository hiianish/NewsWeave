"""Write-once, hash-verified news snapshot storage."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..config import parse_iso_date
from ..schemas import NewsSnapshot, RawFileEntry, SnapshotManifest
from .base import RawResponse

DEFAULT_NEWS_ROOT = Path("data/news")


class SnapshotError(RuntimeError):
    """Base class for snapshot storage errors."""


class SnapshotExistsError(SnapshotError):
    """Raised when attempting to create a snapshot that already exists."""


class SnapshotNotFoundError(SnapshotError):
    """Raised when no snapshot exists for a date."""


class SnapshotIntegrityError(SnapshotError):
    """Raised when a stored snapshot or manifest fails verification."""


def canonical_json_bytes(obj: object) -> bytes:
    """Canonical compact JSON encoding used for snapshot hashes."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SnapshotStore:
    """Filesystem store: ``data/news/<YYYY-MM-DD>/{snapshot,manifest}.json`` + raw responses."""

    def __init__(self, root: str | Path = DEFAULT_NEWS_ROOT):
        self.root = Path(root)

    def date_dir(self, news_date: str) -> Path:
        canonical = parse_iso_date(news_date).isoformat()
        return self.root / canonical

    def snapshot_path(self, news_date: str) -> Path:
        return self.date_dir(news_date) / "snapshot.json"

    def manifest_path(self, news_date: str) -> Path:
        return self.date_dir(news_date) / "manifest.json"

    def raw_dir(self, news_date: str) -> Path:
        return self.date_dir(news_date) / "raw"

    def exists(self, news_date: str) -> bool:
        return self.snapshot_path(news_date).is_file() and self.manifest_path(news_date).is_file()

    def load_manifest(self, news_date: str) -> SnapshotManifest:
        path = self.manifest_path(news_date)
        if not path.is_file():
            raise SnapshotNotFoundError(f"no snapshot manifest for {news_date} at {path}")
        try:
            return SnapshotManifest.model_validate_json(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SnapshotIntegrityError(f"invalid manifest for {news_date}: {exc}") from exc

    def load(self, news_date: str, *, verify: bool = True) -> NewsSnapshot:
        snapshot_file = self.snapshot_path(news_date)
        if not snapshot_file.is_file():
            raise SnapshotNotFoundError(f"no snapshot for {news_date} at {snapshot_file}")
        try:
            snapshot = NewsSnapshot.model_validate_json(snapshot_file.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise SnapshotIntegrityError(f"invalid snapshot for {news_date}: {exc}") from exc
        if snapshot.news_date != parse_iso_date(news_date).isoformat():
            raise SnapshotIntegrityError(
                f"snapshot news_date {snapshot.news_date!r} does not match requested {news_date!r}"
            )
        if verify:
            self.verify(news_date)
        return snapshot

    def verify(self, news_date: str) -> SnapshotManifest:
        """Verify snapshot hash, manifest, raw response hashes and article dates."""
        manifest = self.load_manifest(news_date)
        snapshot = self.load(news_date, verify=False)
        expected_hash = sha256_hex(canonical_json_bytes(snapshot.model_dump(mode="json")))
        if expected_hash != manifest.snapshot_sha256:
            raise SnapshotIntegrityError(
                f"snapshot hash mismatch for {news_date}: manifest {manifest.snapshot_sha256}, "
                f"computed {expected_hash}"
            )
        if manifest.news_date != snapshot.news_date or manifest.counts != snapshot.counts:
            raise SnapshotIntegrityError(f"manifest and snapshot disagree for {news_date}")
        if manifest.article_count != len(snapshot.articles):
            raise SnapshotIntegrityError(f"manifest article_count disagrees with snapshot for {news_date}")
        raw_dir = self.raw_dir(news_date)
        for entry in manifest.raw_files:
            raw_path = raw_dir / entry.name
            if not raw_path.is_file():
                raise SnapshotIntegrityError(f"raw response missing for {news_date}: {entry.name}")
            raw_bytes = raw_path.read_bytes()
            if sha256_hex(raw_bytes) != entry.sha256:
                raise SnapshotIntegrityError(f"raw response hash mismatch for {news_date}: {entry.name}")
        return manifest

    def write(self, snapshot: NewsSnapshot, raw_responses: list[RawResponse] | None = None) -> Path:
        """Write a new snapshot atomically. Existing snapshots are never modified."""
        news_date = snapshot.news_date
        if self.exists(news_date):
            raise SnapshotExistsError(
                f"snapshot for {news_date} already exists at {self.date_dir(news_date)}; "
                "snapshots are write-once"
            )
        snapshot_bytes = canonical_json_bytes(snapshot.model_dump(mode="json"))
        snapshot_sha = sha256_hex(snapshot_bytes)
        date_dir = self.date_dir(news_date)
        raw_dir = self.raw_dir(news_date)
        raw_dir.mkdir(parents=True, exist_ok=True)

        raw_entries: list[RawFileEntry] = []
        for raw in sorted(raw_responses or [], key=lambda r: r.name):
            raw_bytes = raw.content.encode("utf-8")
            (raw_dir / raw.name).write_bytes(raw_bytes)
            raw_entries.append(
                RawFileEntry(name=raw.name, sha256=sha256_hex(raw_bytes), bytes=len(raw_bytes))
            )

        manifest = SnapshotManifest(
            schema_version=1,
            news_date=news_date,
            source=snapshot.source,
            fetched_at=snapshot.fetched_at,
            timezone=snapshot.timezone,
            topic_mapping_version=snapshot.topic_mapping_version,
            snapshot_sha256=snapshot_sha,
            counts=snapshot.counts,
            article_count=len(snapshot.articles),
            raw_files=raw_entries,
        )

        snapshot_path = self.snapshot_path(news_date)
        manifest_path = self.manifest_path(news_date)
        _atomic_write_text(snapshot_path, json.dumps(snapshot.model_dump(mode="json"), indent=2, ensure_ascii=False))
        _atomic_write_text(manifest_path, json.dumps(manifest.model_dump(mode="json"), indent=2, ensure_ascii=False))
        self.verify(news_date)
        return date_dir


def _atomic_write_text(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)
