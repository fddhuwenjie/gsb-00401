"""
In-process diagnostics result cache with history comparison.

Stores the most recent lint results per document URI. The cache lives in process
memory only (no database, no persistence) and keeps at most ``max_history_per_uri``
entries per URI. Every entry records the URI, dialect, document content digest,
production timestamp and the diagnostics themselves. When a new entry is committed
it is diffed against the previous entry to produce added/removed/persisting sets.

Concurrency: each lint run carries a monotonic per-URI version number. A result
whose version is older than the latest committed version is considered stale and is
rejected, so an older asynchronous check can never overwrite a newer result.

Session generations: closing a document (didClose) clears its history and bumps a
per-URI generation counter. Results produced by a lint run from a previous session
(captured generation) are permanently rejected even when their version number would
otherwise compare as "newer" — this matters because version counters reset on close,
so an in-flight check from the old session could otherwise overwrite the reopened
document's results.
"""
import hashlib
from collections import deque
from typing import Deque, Dict, List, Optional, Tuple

from ..core import logger
from ..models import Diagnostic, DiagnosticComparison, DiagnosticEntry


DEFAULT_MAX_HISTORY = 10


def content_digest(text: str) -> str:
    """Compute the SHA-256 hex digest of document content."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def diagnostic_fingerprint(diagnostic: Diagnostic) -> Tuple:
    """
    Identity of a diagnostic used for history comparison.

    Two diagnostics sharing the same severity, rule code, message and start
    position are treated as the same issue across two consecutive lint runs.
    """
    return (
        int(diagnostic.severity),
        diagnostic.code or "",
        diagnostic.message,
        diagnostic.range.start.line,
        diagnostic.range.start.character,
    )


class DiagnosticsCache:
    """In-process, per-URI bounded cache of diagnostics results."""

    def __init__(self, max_history_per_uri: int = DEFAULT_MAX_HISTORY):
        self._max_history = max_history_per_uri
        self._history: Dict[str, Deque[DiagnosticEntry]] = {}
        self._generations: Dict[str, int] = {}
        logger.info(
            f"DiagnosticsCache initialized (max {max_history_per_uri} entries per URI)"
        )

    def current_generation(self, uri: str) -> int:
        """
        Return the current session generation for a URI.

        The generation starts at 0 and is bumped on every ``clear`` (didClose).
        Lint runs capture it at start and must present it again when committing.
        """
        return self._generations.get(uri, 0)

    def add(
        self, entry: DiagnosticEntry, generation: Optional[int] = None
    ) -> Optional[DiagnosticEntry]:
        """
        Commit a diagnostics entry.

        Entries are rejected (never stored, never returned as latest) when:

        * ``generation`` is provided and differs from the URI's current session
          generation — the result comes from a document session that was already
          closed/reopened;
        * the entry's version is older than the latest committed version — an
          older asynchronous lint finishing after a newer one.

        Args:
            entry: The diagnostics entry to commit.
            generation: Session generation captured when the lint run started.

        Returns:
            The committed entry (with ``comparison`` attached when a previous entry
            existed), or ``None`` if the entry is stale.
        """
        if generation is not None and generation != self.current_generation(entry.uri):
            logger.info(
                f"Discarding diagnostics from closed session for {entry.uri}: "
                f"generation {generation} != current {self.current_generation(entry.uri)}"
            )
            return None

        history = self._history.setdefault(
            entry.uri, deque(maxlen=self._max_history)
        )
        latest = history[-1] if history else None

        if latest is not None and entry.version < latest.version:
            logger.info(
                f"Discarding stale diagnostics for {entry.uri}: "
                f"version {entry.version} < latest {latest.version}"
            )
            return None

        if latest is not None:
            entry.comparison = self._compare(latest, entry)

        history.append(entry)
        logger.debug(
            f"Cached diagnostics for {entry.uri} v{entry.version} "
            f"({len(entry.diagnostics)} issues, history size {len(history)})"
        )
        return entry

    def get_latest(self, uri: str) -> Optional[DiagnosticEntry]:
        """Get the most recently committed entry for a URI."""
        history = self._history.get(uri)
        return history[-1] if history else None

    def get_history(self, uri: str) -> List[DiagnosticEntry]:
        """
        Get cached entries for a URI, newest first.

        Args:
            uri: Document URI.

        Returns:
            List of diagnostic entries ordered from newest to oldest.
        """
        history = self._history.get(uri)
        if not history:
            return []
        return list(reversed(history))

    def history_size(self, uri: str) -> int:
        """Get the number of cached entries for a URI."""
        return len(self._history.get(uri, ()))

    def bump_generation(self, uri: str) -> int:
        """
        End the current session generation for a URI without dropping history.

        Used on didOpen: any lint run still in flight from a previous open of
        the same URI captures the old generation and is rejected when it
        finishes. Returns the new generation.
        """
        generation = self._generations.get(uri, 0) + 1
        self._generations[uri] = generation
        return generation

    def clear(self, uri: str) -> None:
        """
        Remove all cached entries for a URI (e.g. on didClose) and end the
        current session generation, so any lint run that started before the
        close can never commit its result afterwards.
        """
        self._history.pop(uri, None)
        self._generations[uri] = self._generations.get(uri, 0) + 1
        logger.debug(
            f"Cleared diagnostics cache for {uri} (generation -> {self._generations[uri]})"
        )

    def clear_all(self) -> None:
        """Remove all cached entries and reset all session generations."""
        self._history.clear()
        self._generations.clear()

    @staticmethod
    def _compare(
        previous: DiagnosticEntry, current: DiagnosticEntry
    ) -> DiagnosticComparison:
        """
        Build the added/removed/persisting diff between two entries.

        Args:
            previous: The earlier diagnostics entry.
            current: The newly produced diagnostics entry.

        Returns:
            A DiagnosticComparison describing issues that were added, removed or
            that persist across both runs.
        """
        previous_by_fingerprint: Dict[Tuple, Diagnostic] = {}
        for diagnostic in previous.diagnostics:
            previous_by_fingerprint[diagnostic_fingerprint(diagnostic)] = diagnostic

        current_fingerprints = set()
        added: List[Diagnostic] = []
        persisting: List[Diagnostic] = []
        for diagnostic in current.diagnostics:
            fingerprint = diagnostic_fingerprint(diagnostic)
            current_fingerprints.add(fingerprint)
            if fingerprint in previous_by_fingerprint:
                persisting.append(diagnostic)
            else:
                added.append(diagnostic)

        removed = [
            diagnostic
            for diagnostic in previous.diagnostics
            if diagnostic_fingerprint(diagnostic) not in current_fingerprints
        ]

        return DiagnosticComparison(
            added=added,
            removed=removed,
            persisting=persisting,
            previousVersion=previous.version,
            previousTimestamp=previous.timestamp,
            previousContentDigest=previous.contentDigest,
        )


# Singleton instance
diagnostics_cache = DiagnosticsCache()


__all__ = [
    "DiagnosticsCache",
    "diagnostics_cache",
    "content_digest",
    "diagnostic_fingerprint",
    "DEFAULT_MAX_HISTORY",
]
