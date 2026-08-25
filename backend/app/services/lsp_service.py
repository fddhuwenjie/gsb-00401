"""
LSP Service orchestrating linting, completion and diagnostics caching.
"""
import asyncio
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from ..config import settings
from ..core import logger, InvalidDialectException
from ..models import (
    Diagnostic,
    CompletionItem,
    LSPRequest,
    LSPResponse,
    DiagnosticComparison,
    DiagnosticHistoryEntry,
    DiagnosticsResult,
)
from .linter_service import linter_service
from .completion_service import completion_service
from .diagnostics_cache import DiagnosticsCache


def _utc_now_iso() -> str:
    """Current UTC timestamp matching the format used by the cache."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


class LSPService:
    """
    Main LSP service that coordinates linting, completion and the in-process
    diagnostics history cache.

    Concurrency model
    -----------------
    Every document mutation (``didOpen``/``didChange``/``setDialect``) bumps a
    monotonic per-URI version before linting. When an asynchronous lint
    completes, its captured version is compared against the current version.
    Stale results are discarded (they never overwrite the cache) and the most
    recent cached entry is returned instead.

    A second guard is the per-URI *session generation*. It is incremented on
    every ``didOpen`` (new session) and every ``didClose`` (session teardown).
    Because ``didClose``/re-``didOpen`` resets the version counter, the version
    check alone cannot detect an in-flight lint from a previous session; the
    generation check closes that race. A lint result is only cached when both
    its version and its generation still match the current values.
    """

    def __init__(self, cache: Optional[DiagnosticsCache] = None):
        self._documents: Dict[str, str] = {}
        self._dialects: Dict[str, str] = {}
        self._versions: Dict[str, int] = {}
        self._generations: Dict[str, int] = {}
        self._cache = cache or DiagnosticsCache()
        self._version_lock = asyncio.Lock()
        logger.info("LSPService initialized")

    def get_dialect(self, uri: str) -> str:
        """Get dialect for a document."""
        return self._dialects.get(uri, settings.DEFAULT_DIALECT)

    def set_dialect(self, uri: str, dialect: str) -> None:
        """
        Set dialect for a document.

        Raises:
            InvalidDialectException: If dialect is not supported.
        """
        if dialect not in settings.SUPPORTED_DIALECTS:
            raise InvalidDialectException(dialect)

        self._dialects[uri] = dialect
        logger.info(f"Set dialect for {uri}: {dialect}")

    async def _next_version(self, uri: str) -> int:
        """Atomically increment and return the version for a URI."""
        async with self._version_lock:
            version = self._versions.get(uri, 0) + 1
            self._versions[uri] = version
            return version

    async def _begin_session(self, uri: str) -> Tuple[int, int]:
        """
        Start a new editing session for a URI.

        Bumps the session generation (invalidating any in-flight lint from a
        previous session) and resets the per-URI version counter to 1. Returns
        ``(generation, version)``.
        """
        async with self._version_lock:
            generation = self._generations.get(uri, 0) + 1
            self._generations[uri] = generation
            self._versions[uri] = 1
            return generation, 1

    def _current_generation(self, uri: str) -> int:
        """Return the current session generation for a URI (0 if never opened)."""
        return self._generations.get(uri, 0)

    async def handle_did_open(
        self,
        uri: str,
        text: str,
        language_id: str = "sql"
    ) -> Dict[str, Any]:
        """Handle textDocument/didOpen notification."""
        self._documents[uri] = text
        logger.info(f"Document opened: {uri}")

        generation, version = await self._begin_session(uri)
        dialect = self.get_dialect(uri)
        return await self._lint_document(uri, version, generation, text, dialect)

    async def handle_did_change(
        self,
        uri: str,
        text: str
    ) -> Dict[str, Any]:
        """Handle textDocument/didChange notification."""
        self._documents[uri] = text

        version = await self._next_version(uri)
        generation = self._current_generation(uri)
        dialect = self.get_dialect(uri)
        return await self._lint_document(uri, version, generation, text, dialect)

    async def handle_did_close(self, uri: str) -> None:
        """Handle textDocument/didClose notification."""
        self._documents.pop(uri, None)
        self._dialects.pop(uri, None)
        self._versions.pop(uri, None)
        # Bump the generation so any lint still running for the closing session
        # is discarded when it completes. The generation itself is retained so
        # that a subsequent didOpen gets a distinct, higher value.
        async with self._version_lock:
            self._generations[uri] = self._generations.get(uri, 0) + 1
        self._cache.clear_uri(uri)
        logger.info(f"Document closed: {uri}")

    async def handle_completion(
        self,
        uri: str,
        line: int,
        character: int
    ) -> List[CompletionItem]:
        """Handle textDocument/completion request."""
        text = self._documents.get(uri, "")
        dialect = self.get_dialect(uri)

        return completion_service.get_completions(text, line, character, dialect)

    async def _lint_document(
        self,
        uri: str,
        version: int,
        generation: int,
        text: str,
        dialect: str,
    ) -> Dict[str, Any]:
        """
        Lint a snapshot of a document and cache the result.

        The text/dialect/version/generation are captured by the caller before
        any ``await`` so concurrent mutations cannot cause the wrong content to
        be linted for a given version. After linting completes the result is
        only cached when *both* the version and the session generation still
        match the current values; otherwise the stale result is discarded
        (never written to the cache) and the most recent cached entry (or an
        empty result when none exists) is returned.
        """
        if not text.strip():
            diagnostics: List[Diagnostic] = []
        else:
            try:
                diagnostics = await linter_service.lint(text, dialect)
                logger.debug(
                    f"Lint completed for {uri} v{version} g{generation}: "
                    f"{len(diagnostics)} issues"
                )
            except Exception as e:
                logger.error(
                    f"Lint failed for {uri} v{version} g{generation}: {e}"
                )
                diagnostics = []

        current_version = self._versions.get(uri, 0)
        current_generation = self._generations.get(uri, 0)

        # Session changed (didClose / re-didOpen while linting). The version
        # counter may have been reset to 1, so version alone cannot detect
        # this; compare the generation as well. Never cache stale diagnostics.
        if generation != current_generation:
            logger.info(
                f"Discarding lint result from a previous session for {uri} "
                f"(g{generation} != g{current_generation})"
            )
            entry, comparison = self._cache.get_latest_with_comparison(uri, dialect)
            if entry is not None:
                return self._build_result_from_entry(uri, entry, comparison)
            # No cached entry for the current session (closed, or reopened but
            # its own lint has not finished yet). Respond with an empty result
            # without persisting the stale diagnostics.
            return self._build_result(
                uri=uri,
                version=max(current_version, 1),
                dialect=dialect,
                content_hash=DiagnosticsCache.content_hash(text),
                diagnostics=[],
                comparison={"added": [], "removed": [], "persisting": []},
            )

        # Same session, but a newer change may have arrived while linting.
        if version < current_version:
            logger.info(
                f"Discarding stale lint result for {uri} "
                f"(v{version} < v{current_version})"
            )
            entry, comparison = self._cache.get_latest_with_comparison(uri, dialect)
            if entry is None:
                # No newer result cached yet; respond with the stale diagnostics
                # but do not persist them.
                return self._build_result(
                    uri, version, dialect,
                    DiagnosticsCache.content_hash(text), diagnostics,
                    {"added": diagnostics, "removed": [], "persisting": []},
                )
            return self._build_result_from_entry(uri, entry, comparison)

        entry, comparison = await self._cache.add_and_compare(
            uri, dialect, text, version, diagnostics
        )
        return self._build_result_from_entry(uri, entry, comparison)

    def _build_result_from_entry(
        self,
        uri: str,
        entry: Dict[str, Any],
        comparison: Dict[str, List[Diagnostic]],
        success: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Build a DiagnosticsResult-shaped dict from a cache entry."""
        return self._build_result(
            uri=uri,
            version=entry["version"],
            dialect=entry["dialect"],
            content_hash=entry["content_hash"],
            diagnostics=entry["diagnostics"],
            timestamp=entry["timestamp"],
            comparison=comparison,
            success=success,
        )

    def _build_result(
        self,
        uri: str,
        version: int,
        dialect: str,
        content_hash: str,
        diagnostics: List[Diagnostic],
        comparison: Dict[str, List[Diagnostic]],
        timestamp: Optional[str] = None,
        success: Optional[bool] = None,
    ) -> Dict[str, Any]:
        """Serialize the diagnostics result including comparison and history."""
        history = [
            DiagnosticHistoryEntry(
                version=h["version"],
                timestamp=h["timestamp"],
                contentHash=h["content_hash"],
                count=len(h["diagnostics"]),
            )
            for h in self._cache.get_history(uri, dialect)
        ]

        result = DiagnosticsResult(
            uri=uri,
            diagnostics=diagnostics,
            version=version,
            dialect=dialect,
            contentHash=content_hash,
            timestamp=timestamp or _utc_now_iso(),
            comparison=DiagnosticComparison(
                added=comparison.get("added", []),
                removed=comparison.get("removed", []),
                persisting=comparison.get("persisting", []),
            ),
            history=history,
            success=success,
        )
        return result.model_dump(exclude_none=True)

    async def process_request(self, request: LSPRequest) -> Optional[LSPResponse]:
        """
        Process an LSP request and return response.

        Returns:
            LSP response or None for notifications.
        """
        method = request.method
        params = request.params or {}

        logger.debug(f"Processing LSP request: {method}")

        try:
            if method == "textDocument/didOpen":
                uri = params.get("textDocument", {}).get("uri", "")
                text = params.get("textDocument", {}).get("text", "")
                language_id = params.get("textDocument", {}).get("languageId", "sql")

                result = await self.handle_did_open(uri, text, language_id)

                return LSPResponse(id=request.id, result=result)

            elif method == "textDocument/didChange":
                uri = params.get("textDocument", {}).get("uri", "")
                changes = params.get("contentChanges", [])
                text = changes[0].get("text", "") if changes else ""

                result = await self.handle_did_change(uri, text)

                return LSPResponse(id=request.id, result=result)

            elif method == "textDocument/didClose":
                uri = params.get("textDocument", {}).get("uri", "")
                await self.handle_did_close(uri)
                return None

            elif method == "textDocument/completion":
                uri = params.get("textDocument", {}).get("uri", "")
                position = params.get("position", {})
                line = position.get("line", 0)
                character = position.get("character", 0)

                items = await self.handle_completion(uri, line, character)

                return LSPResponse(
                    id=request.id,
                    result={"items": [item.model_dump() for item in items]}
                )

            elif method == "setDialect":
                uri = params.get("uri", "file:///editor.sql")
                dialect = params.get("dialect", settings.DEFAULT_DIALECT)

                self.set_dialect(uri, dialect)

                version = await self._next_version(uri)
                generation = self._current_generation(uri)
                text = self._documents.get(uri, "")
                result = await self._lint_document(
                    uri, version, generation, text, dialect
                )
                result["success"] = True

                return LSPResponse(id=request.id, result=result)

            else:
                logger.warning(f"Unknown LSP method: {method}")
                return LSPResponse(
                    id=request.id,
                    error={"code": -32601, "message": f"Method not found: {method}"}
                )

        except InvalidDialectException as e:
            return LSPResponse(
                id=request.id,
                error={"code": e.code, "message": e.message}
            )
        except Exception as e:
            logger.exception(f"Error processing request: {e}")
            return LSPResponse(
                id=request.id,
                error={"code": -32603, "message": str(e)}
            )


# Singleton instance
lsp_service = LSPService()


__all__ = ["LSPService", "lsp_service"]
