"""Hybrid FTS5 + CPU-embedding Web Memory capture, deduplication, and RRF search service."""

from __future__ import annotations

import hashlib
import queue
import re
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Literal, Sequence
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, QThread, Signal

from src.core.models import MemoryMatchSource, WebMemoryEntry, WebMemoryHit
from src.core.shield_policy import normalize_hostname
from src.core.vector_math import (
    cosine_similarity,
    pack_f32_vector,
    reciprocal_rank_fusion,
    unpack_f32_vector,
)
from src.repositories.web_memory_repo import WebMemoryRepository
from src.services.ollama_client import OllamaClient, OllamaError

MAX_CONTENT_CHARS = 30_000
MIN_CONTENT_CHARS = 10
MIN_VECTOR_SIMILARITY = 0.15
_WHITESPACE_RE = re.compile(r"\s+")

CaptureStatus = Literal[
    "saved",
    "unchanged",
    "skipped_ephemeral",
    "skipped_scheme",
    "skipped_excluded",
    "skipped_empty",
]


def normalize_page_text(raw: str, max_chars: int = MAX_CONTENT_CHARS) -> str:
    """Collapse redundant whitespace and cap extracted page text to `max_chars`."""
    collapsed = _WHITESPACE_RE.sub(" ", (raw or "").strip())
    return collapsed[:max_chars]


def compute_content_sha256(normalized_text: str) -> str:
    """Return hex SHA-256 digest of normalized page text."""
    return hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()


def domain_matches_exclusion(domain: str, pattern: str) -> bool:
    """Match a hostname against an exclusion pattern (fnmatch glob or subdomain suffix)."""
    host = normalize_hostname(domain)
    pat = (pattern or "").strip().lower()
    if not host or not pat:
        return False
    if fnmatchcase(host, pat):
        return True
    if pat.startswith("*."):
        suffix = pat[2:]
        return host == suffix or host.endswith(f".{suffix}")
    return host.endswith(f".{pat}")


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """Outcome of attempting to capture a settled page into Web Memory."""

    status: CaptureStatus
    entry: WebMemoryEntry | None = None
    needs_embedding: bool = False


class WebMemoryService:
    """Coordinates exclusions, SHA-256 deduplication, FTS5 search, and RRF hybrid fusion."""

    def __init__(
        self,
        repo: WebMemoryRepository,
        ollama_client: OllamaClient | None = None,
    ) -> None:
        self.repo = repo
        self.ollama_client = ollama_client

    def is_excluded(self, url: str, *, is_ephemeral: bool) -> tuple[bool, CaptureStatus | None]:
        """Return `(True, reason_status)` if URL/workspace must never be indexed."""
        if is_ephemeral:
            return True, "skipped_ephemeral"
        try:
            parsed = urlsplit((url or "").strip())
        except ValueError:
            return True, "skipped_scheme"
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            return True, "skipped_scheme"

        host = normalize_hostname(parsed.hostname or "")
        if not host:
            return True, "skipped_scheme"

        for exclusion in self.repo.list_exclusions():
            if domain_matches_exclusion(host, exclusion.domain_pattern):
                return True, "skipped_excluded"
        return False, None

    def capture_page(
        self,
        *,
        url: str,
        title: str,
        raw_text: str,
        workspace_id: int | None,
        is_ephemeral: bool,
    ) -> CaptureResult:
        """Capture and deduplicate page text into `web_memory` + FTS5."""
        clean_url = (url or "").strip()
        excluded, skip_status = self.is_excluded(clean_url, is_ephemeral=is_ephemeral)
        if excluded:
            assert skip_status is not None
            return CaptureResult(status=skip_status)

        normalized = normalize_page_text(raw_text, max_chars=MAX_CONTENT_CHARS)
        if len(normalized) < MIN_CONTENT_CHARS:
            return CaptureResult(status="skipped_empty")

        domain = normalize_hostname(urlsplit(clean_url).hostname or "")
        sha = compute_content_sha256(normalized)
        entry, content_changed = self.repo.upsert_if_changed(
            url=clean_url,
            domain=domain,
            workspace_id=workspace_id,
            title=title,
            content_text=normalized,
            content_sha256=sha,
        )
        if not content_changed:
            return CaptureResult(status="unchanged", entry=entry, needs_embedding=False)
        return CaptureResult(status="saved", entry=entry, needs_embedding=True)

    def store_embedding(self, entry_id: int, expected_sha256: str, vector: Sequence[float]) -> bool:
        """Pack and persist a `float32` embedding vector for an indexed entry."""
        blob = pack_f32_vector(vector)
        return self.repo.update_embedding(entry_id, expected_sha256, blob)

    def store_embedding_blob(
        self, entry_id: int, expected_sha256: str, embedding_blob: bytes
    ) -> bool:
        """Persist pre-packed `float32` embedding bytes from `EmbeddingWorker`."""
        return self.repo.update_embedding(entry_id, expected_sha256, embedding_blob)

    def search_fts_only(self, query: str, *, limit: int = 20) -> list[WebMemoryHit]:
        """Instant pure-FTS5 search (or recent items when query is blank)."""
        q = (query or "").strip()
        ws_meta = self.repo.get_workspace_meta_map()
        if not q:
            recent = self.repo.list_recent(limit=limit)
            return [self._entry_to_hit(e, e.content_text[:180], 0.0, "fts5", ws_meta) for e in recent]

        fts_rows = self.repo.search_fts(q, limit=limit)
        if not fts_rows:
            return []
        entries = self.repo.get_by_ids([row[0] for row in fts_rows])
        hits: list[WebMemoryHit] = []
        for entry_id, rank, snippet in fts_rows:
            entry = entries.get(entry_id)
            if entry is None:
                continue
            hits.append(
                self._entry_to_hit(
                    entry,
                    snippet or entry.content_text[:180],
                    -rank,
                    "fts5",
                    ws_meta,
                )
            )
        return hits

    def fuse_with_query_vector(
        self,
        query: str,
        query_vector: Sequence[float] | None,
        *,
        limit: int = 20,
    ) -> tuple[list[WebMemoryHit], Literal["hybrid", "fts5"]]:
        """Fuse FTS5 BM25 ranks with vector cosine similarity via RRF when possible."""
        q = (query or "").strip()
        if not q:
            return self.search_fts_only("", limit=limit), "fts5"

        fts_rows = self.repo.search_fts(q, limit=max(limit * 3, 30))
        bm25_ids = [row[0] for row in fts_rows]
        snippet_map = {row[0]: row[2] for row in fts_rows}
        bm25_scores = {row[0]: -row[1] for row in fts_rows}

        if not query_vector or not self.repo.has_any_embeddings():
            ws_meta = self.repo.get_workspace_meta_map()
            entries = self.repo.get_by_ids(bm25_ids[:limit])
            hits = [
                self._entry_to_hit(
                    entries[eid],
                    snippet_map.get(eid) or entries[eid].content_text[:180],
                    bm25_scores.get(eid, 0.0),
                    "fts5",
                    ws_meta,
                )
                for eid in bm25_ids[:limit]
                if eid in entries
            ]
            return hits, "fts5"

        scored_vectors: list[tuple[int, float]] = []
        for entry_id, blob in self.repo.list_embedded_vectors():
            vec = unpack_f32_vector(blob)
            sim = cosine_similarity(query_vector, vec)
            if sim >= MIN_VECTOR_SIMILARITY:
                scored_vectors.append((entry_id, sim))
        scored_vectors.sort(key=lambda item: (-item[1], item[0]))
        vector_ids = [eid for eid, _sim in scored_vectors[: max(limit * 3, 30)]]

        fused = reciprocal_rank_fusion(bm25_ids, vector_ids, k=60)[:limit]
        fused_ids = [eid for eid, _score in fused]
        entries = self.repo.get_by_ids(fused_ids)
        ws_meta = self.repo.get_workspace_meta_map()
        bm25_set = set(bm25_ids)
        vec_set = set(vector_ids)

        hits: list[WebMemoryHit] = []
        for eid, rrf_score in fused:
            entry = entries.get(eid)
            if entry is None:
                continue
            in_bm25 = eid in bm25_set
            in_vec = eid in vec_set
            source: MemoryMatchSource = (
                "hybrid" if (in_bm25 and in_vec) else ("vector" if in_vec else "fts5")
            )
            snippet = snippet_map.get(eid) or entry.content_text[:180]
            hits.append(self._entry_to_hit(entry, snippet, rrf_score, source, ws_meta))
        return hits, "hybrid"

    def search(
        self,
        query: str,
        *,
        limit: int = 20,
        allow_semantic: bool = True,
    ) -> tuple[list[WebMemoryHit], Literal["hybrid", "fts5"]]:
        """Run hybrid BM25 + semantic search, degrading cleanly to pure FTS5 when offline."""
        q = (query or "").strip()
        if not q:
            return self.search_fts_only("", limit=limit), "fts5"

        query_vec: list[float] | None = None
        if allow_semantic and self.ollama_client is not None and self.repo.has_any_embeddings():
            try:
                query_vec = self.ollama_client.embed(q, timeout=5.0)
            except OllamaError:
                query_vec = None

        return self.fuse_with_query_vector(q, query_vec, limit=limit)

    @staticmethod
    def _entry_to_hit(
        entry: WebMemoryEntry,
        snippet_html: str,
        score: float,
        match_source: MemoryMatchSource,
        ws_meta: dict[int, tuple[str, str]],
    ) -> WebMemoryHit:
        ws_name, ws_accent = (
            ws_meta.get(entry.workspace_id, ("Workspace", "#00E5FF"))
            if entry.workspace_id is not None
            else ("Global", "#94A3B8")
        )
        return WebMemoryHit(
            entry_id=entry.id,
            url=entry.url,
            domain=entry.domain,
            workspace_id=entry.workspace_id,
            workspace_name=ws_name,
            workspace_accent=ws_accent,
            title=entry.title,
            snippet_html=snippet_html,
            score=score,
            match_source=match_source,
            captured_at=entry.captured_at,
            updated_at=entry.updated_at,
        )


class EmbeddingWorker(QThread):
    """Background QThread embedding captured pages without touching SQLite directly."""

    embedding_ready = Signal(int, str, bytes)

    def __init__(self, ollama_client: OllamaClient, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.ollama_client = ollama_client
        self._queue: queue.Queue[tuple[int, str, str] | None] = queue.Queue()
        self._stopping = False

    def enqueue(self, entry_id: int, content_sha256: str, title: str, content_text: str) -> None:
        """Queue a captured Web Memory item for CPU embedding."""
        if self._stopping:
            return
        embed_input = f"{title}\n\n{content_text[:4000]}" if title else content_text[:4000]
        self._queue.put((entry_id, content_sha256, embed_input))
        if not self.isRunning():
            self.start()

    def run(self) -> None:
        while not self._stopping:
            try:
                item = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None or self._stopping:
                break
            entry_id, sha256, embed_input = item
            try:
                vec = self.ollama_client.embed(embed_input, timeout=5.0)
            except OllamaError:
                continue
            if not self._stopping and vec:
                blob = pack_f32_vector(vec)
                self.embedding_ready.emit(entry_id, sha256, blob)

    def stop(self, timeout_ms: int = 5000) -> None:
        """Signal the embedding loop to exit and wait cleanly."""
        self._stopping = True
        self._queue.put(None)
        if self.isRunning():
            self.wait(timeout_ms)
