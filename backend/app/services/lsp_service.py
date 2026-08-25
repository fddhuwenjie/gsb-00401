"""
LSP Service orchestrating linting and completion.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from ..config import settings
from ..core import logger, InvalidDialectException
from ..models import (
    Diagnostic,
    DiagnosticEntry,
    CompletionItem,
    LSPRequest,
    LSPResponse,
)
from .linter_service import linter_service
from .completion_service import completion_service
from .diagnostics_cache import diagnostics_cache, content_digest


class LSPService:
    """
    Main LSP service that coordinates linting and completion.
    """
    
    def __init__(self):
        self._documents: Dict[str, str] = {}
        self._dialects: Dict[str, str] = {}
        # Monotonic lint version per URI; used to reject stale async lint results
        self._doc_versions: Dict[str, int] = {}
        logger.info("LSPService initialized")
    
    def get_dialect(self, uri: str) -> str:
        """Get dialect for a document."""
        return self._dialects.get(uri, settings.DEFAULT_DIALECT)
    
    def set_dialect(self, uri: str, dialect: str) -> None:
        """
        Set dialect for a document.
        
        Args:
            uri: Document URI.
            dialect: SQL dialect.
            
        Raises:
            InvalidDialectException: If dialect is not supported.
        """
        if dialect not in settings.SUPPORTED_DIALECTS:
            raise InvalidDialectException(dialect)
        
        self._dialects[uri] = dialect
        logger.info(f"Set dialect for {uri}: {dialect}")
    
    async def handle_did_open(
        self,
        uri: str,
        text: str,
        language_id: str = "sql"
    ) -> DiagnosticEntry:
        """
        Handle textDocument/didOpen notification.
        
        Args:
            uri: Document URI.
            text: Document content.
            language_id: Language identifier.
            
        Returns:
            The committed diagnostics entry.
        """
        self._documents[uri] = text
        # Opening starts a new document session: invalidate any lint run that
        # was still in flight from a previous (already closed) session.
        diagnostics_cache.bump_generation(uri)
        logger.info(f"Document opened: {uri}")

        return await self._lint_and_record(uri, trigger="didOpen")
    
    async def handle_did_change(
        self,
        uri: str,
        text: str
    ) -> DiagnosticEntry:
        """
        Handle textDocument/didChange notification.
        
        Args:
            uri: Document URI.
            text: New document content.
            
        Returns:
            The committed diagnostics entry (or the latest entry if this run was
            superseded by a newer concurrent change).
        """
        self._documents[uri] = text
        
        return await self._lint_and_record(uri, trigger="didChange")
    
    async def handle_did_close(self, uri: str) -> None:
        """
        Handle textDocument/didClose notification.
        
        Args:
            uri: Document URI.
        """
        self._documents.pop(uri, None)
        self._dialects.pop(uri, None)
        self._doc_versions.pop(uri, None)
        # clear() also bumps the session generation, so any lint that started
        # before the close can never commit once it finishes.
        diagnostics_cache.clear(uri)

        logger.info(f"Document closed: {uri}")
    
    async def handle_completion(
        self,
        uri: str,
        line: int,
        character: int
    ) -> List[CompletionItem]:
        """
        Handle textDocument/completion request.
        
        Args:
            uri: Document URI.
            line: Line number (0-indexed).
            character: Character position (0-indexed).
            
        Returns:
            List of completion items.
        """
        text = self._documents.get(uri, "")
        dialect = self.get_dialect(uri)
        
        return completion_service.get_completions(text, line, character, dialect)
    
    async def get_diagnostics_history(self, uri: str) -> List[Dict[str, Any]]:
        """
        Get cached diagnostics history for a URI (newest first).
        
        Args:
            uri: Document URI.
            
        Returns:
            List of serialized diagnostics entries.
        """
        entries = diagnostics_cache.get_history(uri)
        return [self._serialize_entry(entry) for entry in entries]
    
    async def _lint_and_record(
        self,
        uri: str,
        trigger: str
    ) -> DiagnosticEntry:
        """
        Lint the current document state and commit the result to the cache.

        The run captures two pieces of identity at start:

        * a monotonic per-URI ``version`` — a newer change supersedes this run;
        * the cache session ``generation`` — didClose/didOpen end the session.

        When the asynchronous lint finishes, a result is permanently discarded
        (never committed to history, never returned as latest) when either the
        session generation changed (document closed/reopened while the check was
        running) or a newer version was committed meanwhile. This also covers the
        reopen case where version counters reset: an old-session result can no
        longer appear "newer" than the reopened document's results.

        Args:
            uri: Document URI.
            trigger: What triggered the lint (didOpen | didChange | setDialect).

        Returns:
            The diagnostics entry representing the latest known state.
        """
        version = self._next_version(uri)
        session_generation = diagnostics_cache.current_generation(uri)
        text = self._documents.get(uri, "")
        dialect = self.get_dialect(uri)
        digest = content_digest(text)

        diagnostics: List[Diagnostic] = []
        lint_failed = False
        if text.strip():
            try:
                diagnostics = await linter_service.lint(text, dialect)
                logger.debug(
                    f"Lint completed for {uri} v{version}: {len(diagnostics)} issues"
                )
            except Exception as e:
                # A failed lint must not poison the cache: an empty fallback
                # result would be recorded as a "clean" version and make every
                # real issue look removed on the next comparison.
                logger.error(f"Lint failed for {uri} v{version}: {e}")
                lint_failed = True

        # The document may have been closed and/or reopened while the lint was
        # running. Such results belong to a dead session and must be dropped
        # permanently — they must neither overwrite the new session's results
        # nor enter the history.
        if diagnostics_cache.current_generation(uri) != session_generation:
            logger.info(
                f"Discarding lint result for {uri} v{version} from a closed "
                f"session (generation {session_generation}); "
                f"current generation is {diagnostics_cache.current_generation(uri)}"
            )
            latest = diagnostics_cache.get_latest(uri)
            return latest if latest is not None else DiagnosticEntry(
                uri=uri,
                version=version,
                dialect=dialect,
                contentDigest=digest,
                timestamp=datetime.now(timezone.utc),
                diagnostics=diagnostics,
                trigger=trigger,
            )

        entry = DiagnosticEntry(
            uri=uri,
            version=version,
            dialect=dialect,
            contentDigest=digest,
            timestamp=datetime.now(timezone.utc),
            diagnostics=diagnostics,
            trigger=trigger,
        )

        if lint_failed:
            # Return the transient result without committing it to history.
            latest = diagnostics_cache.get_latest(uri)
            return latest if latest is not None else entry

        committed = diagnostics_cache.add(entry, generation=session_generation)
        if committed is None:
            latest = diagnostics_cache.get_latest(uri)
            logger.info(
                f"Stale lint result for {uri} v{version} discarded; "
                f"returning latest v{latest.version if latest else 'unknown'}"
            )
            return latest if latest is not None else entry

        return committed
    
    def _next_version(self, uri: str) -> int:
        """Bump and return the monotonic lint version for a URI."""
        version = self._doc_versions.get(uri, 0) + 1
        self._doc_versions[uri] = version
        return version
    
    @staticmethod
    def _serialize_entry(entry: DiagnosticEntry) -> Dict[str, Any]:
        """Serialize a diagnostics entry to a JSON-RPC friendly dict."""
        data = entry.model_dump(mode="json", exclude_none=True)
        data["diagnosticCount"] = len(entry.diagnostics)
        return data
    
    async def process_request(self, request: LSPRequest) -> Optional[LSPResponse]:
        """
        Process an LSP request and return response.
        
        Args:
            request: LSP request message.
            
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
                
                entry = await self.handle_did_open(uri, text, language_id)
                
                return LSPResponse(
                    id=request.id,
                    result=self._serialize_entry(entry)
                )
            
            elif method == "textDocument/didChange":
                uri = params.get("textDocument", {}).get("uri", "")
                changes = params.get("contentChanges", [])
                text = changes[0].get("text", "") if changes else ""
                
                entry = await self.handle_did_change(uri, text)
                
                return LSPResponse(
                    id=request.id,
                    result=self._serialize_entry(entry)
                )
            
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
                
                # Re-lint with new dialect and record the result
                entry = await self._lint_and_record(uri, trigger="setDialect")
                result = self._serialize_entry(entry)
                result["success"] = True
                
                return LSPResponse(
                    id=request.id,
                    result=result
                )
            
            elif method == "diagnostics/history":
                uri = params.get("uri") or params.get("textDocument", {}).get("uri", "")
                entries = await self.get_diagnostics_history(uri)
                
                return LSPResponse(
                    id=request.id,
                    result={
                        "uri": uri,
                        "entries": entries,
                    }
                )
            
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
