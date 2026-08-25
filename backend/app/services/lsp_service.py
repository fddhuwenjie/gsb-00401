"""
LSP Service orchestrating linting and completion.
"""
import asyncio
from typing import Any, Dict, List, Optional

from ..config import settings
from ..core import logger, InvalidDialectException
from ..models import (
    Diagnostic,
    CompletionItem,
    LSPRequest,
    LSPResponse,
    DiagnosticsParams,
    DiagnosticsHistoryEntry,
)
from .linter_service import linter_service
from .completion_service import completion_service
from .diagnostics_cache import DiagnosticsCache, diagnostics_cache


class LSPService:
    """
    Main LSP service that coordinates linting and completion.
    """
    
    def __init__(self):
        self._documents: Dict[str, str] = {}
        self._dialects: Dict[str, str] = {}
        self._pending_lint: Dict[str, asyncio.Task] = {}
        # Monotonic per-URI sequence used to discard stale async lint results
        self._sequences: Dict[str, int] = {}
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
    ) -> DiagnosticsParams:
        """
        Handle textDocument/didOpen notification.
        
        Args:
            uri: Document URI.
            text: Document content.
            language_id: Language identifier.
            
        Returns:
            Diagnostics with cache metadata and history comparison.
        """
        self._documents[uri] = text
        logger.info(f"Document opened: {uri}")
        
        return await self._lint_document(uri)
    
    async def handle_did_change(
        self,
        uri: str,
        text: str
    ) -> DiagnosticsParams:
        """
        Handle textDocument/didChange notification.
        
        Args:
            uri: Document URI.
            text: New document content.
            
        Returns:
            Diagnostics with cache metadata and history comparison.
        """
        self._documents[uri] = text
        
        # Cancel pending lint task for this document
        if uri in self._pending_lint:
            self._pending_lint[uri].cancel()
        
        return await self._lint_document(uri)
    
    async def handle_did_close(self, uri: str) -> None:
        """
        Handle textDocument/didClose notification.
        
        Args:
            uri: Document URI.
        """
        self._documents.pop(uri, None)
        self._dialects.pop(uri, None)
        self._sequences.pop(uri, None)
        diagnostics_cache.clear(uri)
        
        if uri in self._pending_lint:
            self._pending_lint[uri].cancel()
            del self._pending_lint[uri]
        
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
    
    def _next_sequence(self, uri: str) -> int:
        """Advance and return the monotonic lint sequence for a URI."""
        sequence = self._sequences.get(uri, 0) + 1
        self._sequences[uri] = sequence
        return sequence

    def _params_from_cache(self, uri: str) -> Optional[DiagnosticsParams]:
        """Build diagnostics params from the latest cached entry for a URI."""
        history = diagnostics_cache.get_history(uri)
        if not history:
            return None

        latest = history[-1]
        previous = history[-2] if len(history) > 1 else None
        comparison = DiagnosticsCache.compare(
            latest.diagnostics,
            previous.diagnostics if previous else None,
        )
        return DiagnosticsParams(
            uri=uri,
            diagnostics=latest.diagnostics,
            dialect=latest.dialect,
            digest=latest.digest,
            timestamp=latest.timestamp,
            sequence=latest.sequence,
            comparison=comparison,
        )

    async def _lint_document(self, uri: str) -> DiagnosticsParams:
        """
        Lint a document, cache the result and compare with history.

        A per-URI monotonic sequence guards against concurrent changes:
        if a newer didOpen/didChange arrived while the lint was running,
        the stale result is discarded (never cached) and the latest
        cached state is returned instead.

        Args:
            uri: Document URI.

        Returns:
            Diagnostics params including digest, timestamp, sequence and
            comparison against the previous cached version.
        """
        text = self._documents.get(uri, "")
        dialect = self.get_dialect(uri)
        sequence = self._next_sequence(uri)

        diagnostics: List[Diagnostic] = []
        if text.strip():
            try:
                diagnostics = await linter_service.lint(text, dialect)
                logger.debug(f"Lint completed for {uri}: {len(diagnostics)} issues")
            except Exception as e:
                logger.error(f"Lint failed for {uri}: {e}")

        # Stale guard: a newer change superseded this lint while it ran
        if self._sequences.get(uri) != sequence:
            logger.info(
                f"Discarding stale lint result for {uri} (seq={sequence}, "
                f"latest={self._sequences.get(uri)})"
            )
            cached = self._params_from_cache(uri)
            if cached is not None:
                return cached
            return DiagnosticsParams(uri=uri, diagnostics=[], dialect=dialect, sequence=sequence)

        entry, comparison = diagnostics_cache.add(
            uri=uri,
            dialect=dialect,
            content=text,
            diagnostics=diagnostics,
            sequence=sequence,
        )

        return DiagnosticsParams(
            uri=uri,
            diagnostics=entry.diagnostics,
            dialect=entry.dialect,
            digest=entry.digest,
            timestamp=entry.timestamp,
            sequence=entry.sequence,
            comparison=comparison,
        )

    def get_diagnostics_history(self, uri: str) -> List[DiagnosticsHistoryEntry]:
        """Get cached diagnostics history for a URI (oldest first)."""
        return diagnostics_cache.get_history(uri)
    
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
                
                diagnostics_params = await self.handle_did_open(uri, text, language_id)
                
                return LSPResponse(
                    id=request.id,
                    result=diagnostics_params.model_dump(exclude_none=True)
                )
            
            elif method == "textDocument/didChange":
                uri = params.get("textDocument", {}).get("uri", "")
                changes = params.get("contentChanges", [])
                text = changes[0].get("text", "") if changes else ""
                
                diagnostics_params = await self.handle_did_change(uri, text)
                
                return LSPResponse(
                    id=request.id,
                    result=diagnostics_params.model_dump(exclude_none=True)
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
                
                # Re-lint with new dialect (cached with history comparison)
                diagnostics_params = await self._lint_document(uri)
                
                return LSPResponse(
                    id=request.id,
                    result={
                        "success": True,
                        "dialect": dialect,
                        "uri": uri,
                        "diagnostics": [d.model_dump() for d in diagnostics_params.diagnostics],
                        "digest": diagnostics_params.digest,
                        "timestamp": diagnostics_params.timestamp,
                        "sequence": diagnostics_params.sequence,
                        "comparison": (
                            diagnostics_params.comparison.model_dump()
                            if diagnostics_params.comparison else None
                        ),
                    }
                )
            
            elif method == "textDocument/diagnosticsHistory":
                uri = params.get("uri", "")
                history = self.get_diagnostics_history(uri)
                
                return LSPResponse(
                    id=request.id,
                    result={
                        "uri": uri,
                        "maxEntries": diagnostics_cache.max_entries,
                        "entries": [entry.model_dump() for entry in history],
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
