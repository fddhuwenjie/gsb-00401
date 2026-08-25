"""
In-process diagnostics cache with history comparison.

Stores the most recent N lint results per document URI in memory only
(no database). Each entry records the dialect, a digest of the document
content, the diagnostics and the time they were produced, and supports
comparison against the previous entry (added / resolved / unchanged).
"""
import hashlib
import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from ..core import logger
from ..models import Diagnostic, DiagnosticsComparison, DiagnosticsHistoryEntry


def compute_digest(content: str) -> str:
    """Compute a short SHA-256 digest of document content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]


def diagnostic_fingerprint(diagnostic: Diagnostic) -> str:
    """
    Compute a stable identity for a diagnostic.

    Two diagnostics are considered the same problem when rule code,
    message and range all match.
    """
    raw = (
        f"{diagnostic.code}|{diagnostic.message}|"
        f"{diagnostic.range.start.line}:{diagnostic.range.start.character}|"
        f"{diagnostic.range.end.line}:{diagnostic.range.end.character}"
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


class DiagnosticsCache:
    """
    Per-URI, in-memory diagnostics history cache.

    Thread-safe: linting runs in a thread pool, so cache mutations are
    guarded by a lock. Keeps at most ``max_entries`` entries per URI.
    """

    def __init__(self, max_entries: int = 10):
        self._max_entries = max_entries
        self._history: Dict[str, Deque[DiagnosticsHistoryEntry]] = {}
        self._lock = threading.Lock()

    @property
    def max_entries(self) -> int:
        return self._max_entries

    def add(
        self,
        uri: str,
        dialect: str,
        content: str,
        diagnostics: List[Diagnostic],
        sequence: int,
        timestamp: Optional[float] = None,
    ) -> Tuple[DiagnosticsHistoryEntry, DiagnosticsComparison]:
        """
        Append a new entry for a URI and compare it with the previous one.

        Returns:
            Tuple of (new entry, comparison against the previous entry).
        """
        ts = timestamp if timestamp is not None else time.time()
        entry = DiagnosticsHistoryEntry(
            uri=uri,
            dialect=dialect,
            digest=compute_digest(content),
            diagnostics=list(diagnostics),
            timestamp=ts,
            sequence=sequence,
        )

        with self._lock:
            history = self._history.setdefault(
                uri, deque(maxlen=self._max_entries)
            )
            previous = history[-1] if history else None
            history.append(entry)

        comparison = self.compare(entry.diagnostics, previous.diagnostics if previous else None)
        logger.debug(
            f"Cached diagnostics for {uri} (seq={sequence}, digest={entry.digest}): "
            f"+{len(comparison.added)} -{len(comparison.resolved)} ={len(comparison.unchanged)}"
        )
        return entry, comparison

    @staticmethod
    def compare(
        current: List[Diagnostic],
        previous: Optional[List[Diagnostic]],
    ) -> DiagnosticsComparison:
        """
        Compare current diagnostics with a previous version.

        Args:
            current: Diagnostics of the newer version.
            previous: Diagnostics of the older version (None for first version).

        Returns:
            Comparison with added / resolved / unchanged diagnostics.
        """
        if previous is None:
            return DiagnosticsComparison(added=list(current), resolved=[], unchanged=[])

        current_by_fp: Dict[str, Diagnostic] = {}
        for d in current:
            current_by_fp.setdefault(diagnostic_fingerprint(d), d)

        previous_by_fp: Dict[str, Diagnostic] = {}
        for d in previous:
            previous_by_fp.setdefault(diagnostic_fingerprint(d), d)

        added = [d for fp, d in current_by_fp.items() if fp not in previous_by_fp]
        unchanged = [d for fp, d in current_by_fp.items() if fp in previous_by_fp]
        resolved = [d for fp, d in previous_by_fp.items() if fp not in current_by_fp]

        return DiagnosticsComparison(added=added, resolved=resolved, unchanged=unchanged)

    def get_history(self, uri: str) -> List[DiagnosticsHistoryEntry]:
        """Get cached history for a URI, oldest first (up to max_entries)."""
        with self._lock:
            return list(self._history.get(uri, []))

    def get_latest(self, uri: str) -> Optional[DiagnosticsHistoryEntry]:
        """Get the most recent cached entry for a URI."""
        with self._lock:
            history = self._history.get(uri)
            return history[-1] if history else None

    def clear(self, uri: str) -> None:
        """Drop cached history for a URI (e.g. on didClose)."""
        with self._lock:
            self._history.pop(uri, None)

    def clear_all(self) -> None:
        """Drop all cached history (mainly for tests)."""
        with self._lock:
            self._history.clear()


# Singleton instance
diagnostics_cache = DiagnosticsCache()


__all__ = [
    "DiagnosticsCache",
    "diagnostics_cache",
    "compute_digest",
    "diagnostic_fingerprint",
]
