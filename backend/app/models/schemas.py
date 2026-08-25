"""
Pydantic schemas for LSP protocol messages.
"""
from enum import IntEnum
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class DiagnosticSeverity(IntEnum):
    """LSP Diagnostic severity levels."""
    ERROR = 1
    WARNING = 2
    INFORMATION = 3
    HINT = 4


class CompletionItemKind(IntEnum):
    """LSP Completion item kinds."""
    TEXT = 1
    METHOD = 2
    FUNCTION = 3
    CONSTRUCTOR = 4
    FIELD = 5
    VARIABLE = 6
    CLASS = 7
    INTERFACE = 8
    MODULE = 9
    PROPERTY = 10
    UNIT = 11
    VALUE = 12
    ENUM = 13
    KEYWORD = 14
    SNIPPET = 15
    COLOR = 16
    FILE = 17
    REFERENCE = 18
    FOLDER = 19
    ENUM_MEMBER = 20
    CONSTANT = 21
    STRUCT = 22
    EVENT = 23
    OPERATOR = 24
    TYPE_PARAMETER = 25


class Position(BaseModel):
    """Position in a text document (0-indexed)."""
    line: int = Field(..., ge=0, description="Line number (0-indexed)")
    character: int = Field(..., ge=0, description="Character offset (0-indexed)")


class Range(BaseModel):
    """Range in a text document."""
    start: Position
    end: Position


class Diagnostic(BaseModel):
    """Represents a diagnostic (error, warning, etc.)."""
    range: Range
    severity: DiagnosticSeverity = DiagnosticSeverity.ERROR
    code: Optional[str] = None
    source: str = "sqlfluff"
    message: str


class TextDocumentItem(BaseModel):
    """Text document item for didOpen notification."""
    uri: str
    languageId: str = "sql"
    version: int = 1
    text: str


class TextDocumentContentChangeEvent(BaseModel):
    """Content change event for didChange notification."""
    text: str
    range: Optional[Range] = None


class CompletionItem(BaseModel):
    """Completion item for code completion."""
    label: str
    kind: CompletionItemKind = CompletionItemKind.KEYWORD
    detail: Optional[str] = None
    documentation: Optional[str] = None
    insertText: Optional[str] = None
    sortText: Optional[str] = None


class LSPMessage(BaseModel):
    """Base LSP message structure."""
    jsonrpc: str = "2.0"


class LSPRequest(LSPMessage):
    """LSP request message."""
    id: Optional[Union[int, str]] = None
    method: str
    params: Optional[Dict[str, Any]] = None


class LSPResponse(LSPMessage):
    """LSP response message."""
    id: Optional[Union[int, str]] = None
    result: Optional[Any] = None
    error: Optional[Dict[str, Any]] = None


class DiagnosticChange(BaseModel):
    """A single diagnostic annotated with its change state vs the previous version."""
    diagnostic: Diagnostic
    fingerprint: str


class DiagnosticsComparison(BaseModel):
    """
    Comparison between the current diagnostics snapshot and the previous one.

    Buckets are computed from diagnostic fingerprints:
    - ``added``: present now but not in the previous version.
    - ``removed``: present in the previous version but gone now.
    - ``persisted``: present in both versions.
    """
    added: List[Diagnostic] = Field(default_factory=list)
    removed: List[Diagnostic] = Field(default_factory=list)
    persisted: List[Diagnostic] = Field(default_factory=list)
    previous_sequence: Optional[int] = None
    previous_created_at: Optional[float] = None
    has_previous: bool = False


class DiagnosticsParams(BaseModel):
    """
    Parameters for publishDiagnostics notification.

    The core ``uri``/``diagnostics`` fields are unchanged for backward
    compatibility; the remaining fields are optional additions that describe
    the cached snapshot and its comparison against the previous version.
    """
    uri: str
    diagnostics: List[Diagnostic]
    dialect: Optional[str] = None
    sequence: Optional[int] = None
    created_at: Optional[float] = None
    content_digest: Optional[str] = None
    comparison: Optional[DiagnosticsComparison] = None


class DiagnosticsSnapshotSummary(BaseModel):
    """Lightweight summary of a cached diagnostics snapshot for history views."""
    sequence: int
    created_at: float
    content_digest: str
    dialect: str
    diagnostic_count: int


class DiagnosticsHistoryParams(BaseModel):
    """Result payload for a diagnostics/history request."""
    uri: str
    snapshots: List[DiagnosticsSnapshotSummary] = Field(default_factory=list)


class CompletionParams(BaseModel):
    """Parameters for completion request."""
    uri: str
    position: Position


class SetDialectParams(BaseModel):
    """Parameters for setDialect request."""
    dialect: str


__all__ = [
    "Position",
    "Range",
    "Diagnostic",
    "DiagnosticSeverity",
    "TextDocumentItem",
    "TextDocumentContentChangeEvent",
    "CompletionItem",
    "CompletionItemKind",
    "LSPMessage",
    "LSPRequest",
    "LSPResponse",
    "DiagnosticsParams",
    "DiagnosticChange",
    "DiagnosticsComparison",
    "DiagnosticsSnapshotSummary",
    "DiagnosticsHistoryParams",
    "CompletionParams",
    "SetDialectParams",
]
