"""
In-process diagnostics cache with history comparison.

Stores the most recent diagnostics results per (URI, dialect) and computes
the diff (added / removed / persisting) between consecutive versions. All
data is held in memory only - no database or persistent storage is used.
"""
import asyncio
import hashlib
from collections import deque
from datetime import datetime, timezone
from typing import Deque, Dict, List, Optional, Tuple

from ..core import logger
from ..models import Diagnostic


class DiagnosticsCache:
    """
    In-memory cache of diagnostics results grouped by URI and dialect.

    Each key keeps at most ``max_history`` entries (newest last). Every entry
    records the document version, dialect, content hash, generation timestamp
    and the list of diagnostics produced for that version.
    """

    DEFAULT_MAX_HISTORY = 10

    def __init__(self, max_history: int = DEFAULT_MAX_HISTORY):
        self._max_history = max_history
        self._cache: Dict[Tuple[str, str], Deque[dict]] = {}
        self._lock = asyncio.Lock()
        logger.info(
            f"DiagnosticsCache initialized (max_history={self._max_history})"
        )

    @staticmethod
    def content_hash(text: str) -> str:
        """Return a stable SHA-256 hex digest of the document content."""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _fingerprint(diagnostic: Diagnostic) -> str:
        """
        Build a stable identity key for a diagnostic.

        A diagnostic is considered the "same" issue across versions when its
        rule code, message and starting position are identical.
        """
        start = diagnostic.range.start
        code = diagnostic.code or ""
        return f"{code}|{diagnostic.message}|{start.line}|{start.character}"

    @staticmethod
    def _now_iso() -> str:
        """Return the current UTC time as an ISO-8601 string with a Z suffix."""
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
            "+00:00", "Z"
        )

    @staticmethod
    def _key(uri: str, dialect: str) -> Tuple[str, str]:
        return (uri, dialect)

    @staticmethod
    def _compare(
        previous: Optional[dict], current: List[Diagnostic]
    ) -> Dict[str, List[Diagnostic]]:
        """Compute added/removed/persisting diagnostics against a previous entry."""
        if previous is None:
            return {
                "added": list(current),
                "removed": [],
                "persisting": [],
            }

        prev_map: Dict[str, Diagnostic] = {}
        for diag in previous["diagnostics"]:
            prev_map[DiagnosticsCache._fingerprint(diag)] = diag

        curr_map: Dict[str, Diagnostic] = {}
        for diag in current:
            curr_map[DiagnosticsCache._fingerprint(diag)] = diag

        added = [d for fp, d in curr_map.items() if fp not in prev_map]
        removed = [d for fp, d in prev_map.items() if fp not in curr_map]
        persisting = [d for fp, d in curr_map.items() if fp in prev_map]

        return {"added": added, "removed": removed, "persisting": persisting}

    async def add_and_compare(
        self,
        uri: str,
        dialect: str,
        text: str,
        version: int,
        diagnostics: List[Diagnostic],
    ) -> Tuple[dict, Dict[str, List[Diagnostic]]]:
        """
        Store a new diagnostics entry and compute its diff against the prior one.

        The read (previous entry) and write (append) are performed atomically
        so concurrent callers cannot interleave and produce a mismatched diff.

        Returns:
            A tuple of ``(entry, comparison)``.
        """
        key = self._key(uri, dialect)
        diagnostics_copy = list(diagnostics)

        async with self._lock:
            if key not in self._cache:
                self._cache[key] = deque(maxlen=self._max_history)

            bucket = self._cache[key]
            previous = bucket[-1] if bucket else None
            comparison = self._compare(previous, diagnostics_copy)

            entry = {
                "version": version,
                "dialect": dialect,
                "content_hash": self.content_hash(text),
                "timestamp": self._now_iso(),
                "diagnostics": diagnostics_copy,
            }
            bucket.append(entry)

        logger.debug(
            f"Cached diagnostics v{version} for {uri} ({dialect}): "
            f"{len(diagnostics_copy)} issues "
            f"(+{len(comparison['added'])}/-{len(comparison['removed'])}/"
            f"={len(comparison['persisting'])})"
        )
        return entry, comparison

    def get_latest_with_comparison(
        self, uri: str, dialect: str
    ) -> Tuple[Optional[dict], Optional[Dict[str, List[Diagnostic]]]]:
        """
        Return the newest cached entry together with a freshly computed diff.

        This is used when a lint result is discarded as stale so the caller
        can still respond with the most up-to-date cached state.
        """
        key = self._key(uri, dialect)
        bucket = self._cache.get(key)
        if not bucket:
            return None, None

        latest = bucket[-1]
        previous = bucket[-2] if len(bucket) >= 2 else None
        comparison = self._compare(previous, latest["diagnostics"])
        return latest, comparison

    def get_history(self, uri: str, dialect: str) -> List[dict]:
        """Return cached entries for a URI/dialect, newest first."""
        key = self._key(uri, dialect)
        bucket = self._cache.get(key)
        if not bucket:
            return []
        return list(reversed(bucket))

    def clear_uri(self, uri: str) -> int:
        """Remove all cached entries (across dialects) for a URI."""
        keys_to_remove = [k for k in self._cache if k[0] == uri]
        for key in keys_to_remove:
            del self._cache[key]
        if keys_to_remove:
            logger.debug(f"Cleared diagnostics cache for {uri}")
        return len(keys_to_remove)


__all__ = ["DiagnosticsCache"]
