"""
In-process diagnostics cache with history comparison.

Keeps the most recent snapshots (default 10) per document URI so the frontend
can compare the current diagnostics against the previous version. Everything is
held in memory only -- there is no database and nothing is persisted across
process restarts.

Concurrency: ``didOpen``/``didChange`` handlers may run linting asynchronously
and finish out of order. Each snapshot carries a monotonic sequence number
allocated *before* linting starts; :meth:`store` refuses to record a snapshot
whose sequence is older than the newest snapshot already stored for the URI, so
a slow older lint can never overwrite a newer result.
"""
import hashlib
import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from ..core import logger
from ..models import (
    Diagnostic,
    DiagnosticsComparison,
    DiagnosticsSnapshotSummary,
)


def compute_content_digest(text: str) -> str:
    """Return a short, stable digest of document content."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def diagnostic_fingerprint(diagnostic: Diagnostic) -> str:
    """
    Build a stable fingerprint identifying a diagnostic across versions.

    The fingerprint intentionally ignores volatile bits and keys on the
    logical problem: position, rule code, severity and message.
    """
    start = diagnostic.range.start
    end = diagnostic.range.end
    parts = (
        str(start.line),
        str(start.character),
        str(end.line),
        str(end.character),
        str(int(diagnostic.severity)),
        diagnostic.code or "",
        diagnostic.source,
        diagnostic.message,
    )
    raw = "|".join(parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


class DiagnosticsSnapshot:
    """A single cached diagnostics result for a document."""

    def __init__(
        self,
        uri: str,
        dialect: str,
        content_digest: str,
        diagnostics: List[Diagnostic],
        sequence: int,
        created_at: float,
    ) -> None:
        self.uri = uri
        self.dialect = dialect
        self.content_digest = content_digest
        self.diagnostics = diagnostics
        self.sequence = sequence
        self.created_at = created_at
        # Precompute fingerprint -> diagnostic map for comparisons.
        self._by_fingerprint: Dict[str, Diagnostic] = {
            diagnostic_fingerprint(d): d for d in diagnostics
        }

    @property
    def fingerprints(self) -> Dict[str, Diagnostic]:
        return self._by_fingerprint

    def to_summary(self) -> DiagnosticsSnapshotSummary:
        return DiagnosticsSnapshotSummary(
            sequence=self.sequence,
            created_at=self.created_at,
            content_digest=self.content_digest,
            dialect=self.dialect,
            diagnostic_count=len(self.diagnostics),
        )


class DiagnosticsCache:
    """
    Thread-safe, in-process cache of recent diagnostics snapshots per URI.

    Snapshots are keyed by URI; the (dialect, content_digest) pair is stored on
    each snapshot so history views can distinguish dialect/content variants.
    """

    def __init__(self, max_history: int = 10) -> None:
        self._max_history = max_history
        self._store: Dict[str, Deque[DiagnosticsSnapshot]] = {}
        self._lock = threading.Lock()
        self._sequence = 0
        logger.info(f"DiagnosticsCache initialized (max_history={max_history})")

    def next_sequence(self) -> int:
        """
        Allocate a monotonically increasing sequence number.

        Callers should allocate a sequence *before* starting an async lint and
        pass it back to :meth:`store`, so out-of-order completions are ordered
        by request time rather than completion time.
        """
        with self._lock:
            self._sequence += 1
            return self._sequence

    def store(
        self,
        uri: str,
        dialect: str,
        content_digest: str,
        diagnostics: List[Diagnostic],
        sequence: int,
        created_at: Optional[float] = None,
    ) -> Optional[DiagnosticsSnapshot]:
        """
        Store a snapshot unless a newer one already exists for the URI.

        Returns the stored snapshot, or ``None`` if it was rejected as stale
        (its sequence is not greater than the newest snapshot's sequence).
        """
        if created_at is None:
            created_at = time.time()

        with self._lock:
            history = self._store.get(uri)
            if history and history[-1].sequence >= sequence:
                logger.debug(
                    f"Rejecting stale diagnostics for {uri}: "
                    f"seq={sequence} <= latest={history[-1].sequence}"
                )
                return None

            if history is None:
                history = deque(maxlen=self._max_history)
                self._store[uri] = history

            snapshot = DiagnosticsSnapshot(
                uri=uri,
                dialect=dialect,
                content_digest=content_digest,
                diagnostics=diagnostics,
                sequence=sequence,
                created_at=created_at,
            )
            history.append(snapshot)
            logger.debug(
                f"Stored diagnostics for {uri}: seq={sequence}, "
                f"count={len(diagnostics)}, history={len(history)}"
            )
            return snapshot

    def latest(self, uri: str) -> Optional[DiagnosticsSnapshot]:
        """Return the most recent snapshot for a URI, if any."""
        with self._lock:
            history = self._store.get(uri)
            return history[-1] if history else None

    def compare_with_previous(self, uri: str) -> DiagnosticsComparison:
        """
        Compare the latest snapshot against the immediately previous one.

        If there is no previous snapshot, ``has_previous`` is ``False`` and all
        current diagnostics are reported as ``added``.
        """
        with self._lock:
            history = self._store.get(uri)
            if not history:
                return DiagnosticsComparison(has_previous=False)

            current = history[-1]
            previous = history[-2] if len(history) >= 2 else None

            current_fps = current.fingerprints
            if previous is None:
                return DiagnosticsComparison(
                    added=list(current_fps.values()),
                    removed=[],
                    persisted=[],
                    has_previous=False,
                )

            previous_fps = previous.fingerprints
            added = [d for fp, d in current_fps.items() if fp not in previous_fps]
            persisted = [d for fp, d in current_fps.items() if fp in previous_fps]
            removed = [d for fp, d in previous_fps.items() if fp not in current_fps]

            return DiagnosticsComparison(
                added=added,
                removed=removed,
                persisted=persisted,
                previous_sequence=previous.sequence,
                previous_created_at=previous.created_at,
                has_previous=True,
            )

    def history(self, uri: str) -> List[DiagnosticsSnapshotSummary]:
        """Return summaries of all cached snapshots for a URI, newest last."""
        with self._lock:
            history = self._store.get(uri)
            if not history:
                return []
            return [snapshot.to_summary() for snapshot in history]

    def clear(self, uri: str) -> None:
        """Drop all cached snapshots for a URI (e.g. on didClose)."""
        with self._lock:
            self._store.pop(uri, None)

    def reset(self) -> None:
        """Clear the entire cache. Primarily for tests."""
        with self._lock:
            self._store.clear()
            self._sequence = 0


# Singleton instance
diagnostics_cache = DiagnosticsCache()


__all__ = [
    "DiagnosticsCache",
    "DiagnosticsSnapshot",
    "diagnostics_cache",
    "compute_content_digest",
    "diagnostic_fingerprint",
]
