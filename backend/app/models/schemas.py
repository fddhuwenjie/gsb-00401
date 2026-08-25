"""
Pydantic schemas for LSP protocol messages.
"""
from datetime import datetime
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


class DiagnosticsParams(BaseModel):
    """Parameters for publishDiagnostics notification."""
    uri: str
    diagnostics: List[Diagnostic]


class DiagnosticComparison(BaseModel):
    """
    Diff of diagnostics between the current lint result and the previous one.

    - added: issues present in the current result but not in the previous one
    - removed: issues present in the previous result but not in the current one
    - persisting: issues present in both results
    """
    added: List[Diagnostic] = Field(default_factory=list)
    removed: List[Diagnostic] = Field(default_factory=list)
    persisting: List[Diagnostic] = Field(default_factory=list)
    previousVersion: Optional[int] = None
    previousTimestamp: Optional[datetime] = None
    previousContentDigest: Optional[str] = None


class DiagnosticEntry(BaseModel):
    """
    A single cached diagnostics result produced by didOpen/didChange/setDialect.

    Entries are kept in-process only (no database) and capped per document URI.
    """
    uri: str
    version: int = Field(..., ge=1, description="Monotonic lint version for the URI")
    dialect: str
    contentDigest: str = Field(..., description="SHA-256 hex digest of the document text")
    timestamp: datetime = Field(..., description="UTC time when the diagnostics were produced")
    diagnostics: List[Diagnostic] = Field(default_factory=list)
    trigger: str = Field("didChange", description="What triggered the lint: didOpen | didChange | setDialect")
    comparison: Optional[DiagnosticComparison] = None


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
    "DiagnosticComparison",
    "DiagnosticEntry",
    "CompletionParams",
    "SetDialectParams",
]
