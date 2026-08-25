"""
Unit tests for the in-process diagnostics cache and LSP service
cache/concurrency integration.
"""
import asyncio
import time

import pytest

from app.models import Diagnostic, DiagnosticSeverity, LSPRequest, Position, Range
from app.services.diagnostics_cache import (
    DiagnosticsCache,
    compute_digest,
    diagnostic_fingerprint,
    diagnostics_cache,
)
from app.services.lsp_service import LSPService
from app.services import linter_service


def make_diagnostic(
    message: str = "test issue",
    code: str = "LT01",
    line: int = 0,
    character: int = 0,
) -> Diagnostic:
    """Build a diagnostic for tests."""
    return Diagnostic(
        range=Range(
            start=Position(line=line, character=character),
            end=Position(line=line, character=character + 1),
        ),
        severity=DiagnosticSeverity.WARNING,
        code=code,
        source="sqlfluff",
        message=message,
    )


class TestComputeDigest:
    """Tests for content digest computation."""

    def test_digest_stable_for_same_content(self):
        assert compute_digest("SELECT 1") == compute_digest("SELECT 1")

    def test_digest_differs_for_different_content(self):
        assert compute_digest("SELECT 1") != compute_digest("SELECT 2")

    def test_digest_length(self):
        assert len(compute_digest("SELECT 1")) == 16


class TestDiagnosticFingerprint:
    """Tests for diagnostic identity fingerprints."""

    def test_same_diagnostic_same_fingerprint(self):
        d1 = make_diagnostic()
        d2 = make_diagnostic()
        assert diagnostic_fingerprint(d1) == diagnostic_fingerprint(d2)

    def test_different_message_different_fingerprint(self):
        d1 = make_diagnostic(message="a")
        d2 = make_diagnostic(message="b")
        assert diagnostic_fingerprint(d1) != diagnostic_fingerprint(d2)

    def test_different_position_different_fingerprint(self):
        d1 = make_diagnostic(line=0)
        d2 = make_diagnostic(line=1)
        assert diagnostic_fingerprint(d1) != diagnostic_fingerprint(d2)

    def test_different_code_different_fingerprint(self):
        d1 = make_diagnostic(code="LT01")
        d2 = make_diagnostic(code="PRS")
        assert diagnostic_fingerprint(d1) != diagnostic_fingerprint(d2)


class TestDiagnosticsCache:
    """Tests for DiagnosticsCache storage and comparison."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache(max_entries=10)

    def test_add_entry_stores_metadata(self, cache):
        entry, comparison = cache.add(
            uri="file:///a.sql",
            dialect="ansi",
            content="SELECT 1",
            diagnostics=[make_diagnostic()],
            sequence=1,
            timestamp=1234567890.0,
        )

        assert entry.uri == "file:///a.sql"
        assert entry.dialect == "ansi"
        assert entry.digest == compute_digest("SELECT 1")
        assert entry.timestamp == 1234567890.0
        assert entry.sequence == 1
        assert len(entry.diagnostics) == 1
        # First version: everything is "added"
        assert len(comparison.added) == 1
        assert comparison.resolved == []
        assert comparison.unchanged == []

    def test_history_capped_at_max_entries(self, cache):
        for i in range(15):
            cache.add(
                uri="file:///a.sql",
                dialect="ansi",
                content=f"SELECT {i}",
                diagnostics=[],
                sequence=i + 1,
            )

        history = cache.get_history("file:///a.sql")
        assert len(history) == 10
        # Oldest entries evicted: sequences 6..15 remain
        assert [e.sequence for e in history] == list(range(6, 16))

    def test_history_isolated_per_uri(self, cache):
        cache.add("file:///a.sql", "ansi", "SELECT 1", [], 1)
        cache.add("file:///b.sql", "hive", "SELECT 2", [], 1)

        assert len(cache.get_history("file:///a.sql")) == 1
        assert len(cache.get_history("file:///b.sql")) == 1
        assert cache.get_latest("file:///a.sql").dialect == "ansi"
        assert cache.get_latest("file:///b.sql").dialect == "hive"

    def test_get_latest_empty(self, cache):
        assert cache.get_latest("file:///missing.sql") is None
        assert cache.get_history("file:///missing.sql") == []

    def test_clear_removes_history(self, cache):
        cache.add("file:///a.sql", "ansi", "SELECT 1", [], 1)
        cache.clear("file:///a.sql")
        assert cache.get_history("file:///a.sql") == []

    def test_compare_added_resolved_unchanged(self, cache):
        kept = make_diagnostic(message="kept", code="LT01")
        removed = make_diagnostic(message="removed", code="PRS")
        added = make_diagnostic(message="added", code="CV01", line=2)

        cache.add("file:///a.sql", "ansi", "v1", [kept, removed], 1)
        _, comparison = cache.add("file:///a.sql", "ansi", "v2", [kept, added], 2)

        assert [d.message for d in comparison.added] == ["added"]
        assert [d.message for d in comparison.resolved] == ["removed"]
        assert [d.message for d in comparison.unchanged] == ["kept"]

    def test_compare_with_no_previous(self):
        current = [make_diagnostic()]
        comparison = DiagnosticsCache.compare(current, None)
        assert comparison.added == current
        assert comparison.resolved == []
        assert comparison.unchanged == []

    def test_compare_identical_sets(self):
        diags = [make_diagnostic(message="x"), make_diagnostic(message="y", line=1)]
        comparison = DiagnosticsCache.compare(diags, list(diags))
        assert comparison.added == []
        assert comparison.resolved == []
        assert len(comparison.unchanged) == 2

    def test_default_timestamp_is_now(self, cache):
        before = time.time()
        entry, _ = cache.add("file:///a.sql", "ansi", "SELECT 1", [], 1)
        after = time.time()
        assert before <= entry.timestamp <= after


class TestLSPServiceCacheIntegration:
    """Tests for LSP service caching and concurrency guard."""

    @pytest.fixture
    def service(self):
        diagnostics_cache.clear_all()
        svc = LSPService()
        yield svc
        diagnostics_cache.clear_all()

    @pytest.mark.asyncio
    async def test_did_open_caches_entry(self, service):
        params = await service.handle_did_open("file:///u1.sql", "SELECT 1")

        assert params.digest == compute_digest("SELECT 1")
        assert params.timestamp is not None
        assert params.sequence == 1
        assert params.comparison is not None

        latest = diagnostics_cache.get_latest("file:///u1.sql")
        assert latest is not None
        assert latest.digest == params.digest

    @pytest.mark.asyncio
    async def test_did_change_appends_history_and_compares(self, service):
        await service.handle_did_open("file:///u2.sql", "SELECT 1")
        params = await service.handle_did_change("file:///u2.sql", "SELECT 2")

        assert params.sequence == 2
        history = diagnostics_cache.get_history("file:///u2.sql")
        assert len(history) == 2
        assert history[0].digest == compute_digest("SELECT 1")
        assert history[1].digest == compute_digest("SELECT 2")

    @pytest.mark.asyncio
    async def test_did_close_clears_cache(self, service):
        await service.handle_did_open("file:///u3.sql", "SELECT 1")
        await service.handle_did_close("file:///u3.sql")

        assert diagnostics_cache.get_history("file:///u3.sql") == []

    @pytest.mark.asyncio
    async def test_stale_lint_result_is_discarded(self, service, monkeypatch):
        """A lint superseded while running must not be cached."""
        uri = "file:///u4.sql"
        service._documents[uri] = "SELECT stale"

        async def fake_lint(text, dialect, timeout=None):
            # Simulate a newer didChange arriving while lint runs
            service._sequences[uri] += 1
            return [make_diagnostic(message="stale issue")]

        monkeypatch.setattr(linter_service, "lint", fake_lint)

        params = await service._lint_document(uri)

        # Stale result discarded: nothing cached, no diagnostics returned
        assert diagnostics_cache.get_history(uri) == []
        assert params.diagnostics == []
        assert params.digest is None

    @pytest.mark.asyncio
    async def test_concurrent_changes_newer_wins(self, service, monkeypatch):
        """Concurrent didChange: the older async lint must not overwrite the newer result."""
        uri = "file:///u5.sql"
        gate = asyncio.Event()
        calls = {"count": 0}

        async def fake_lint(text, dialect, timeout=None):
            calls["count"] += 1
            if calls["count"] == 1:
                # First (older) lint is slow
                await gate.wait()
                return [make_diagnostic(message="old issue")]
            return [make_diagnostic(message="new issue")]

        monkeypatch.setattr(linter_service, "lint", fake_lint)

        # Start older change (will block inside lint)
        older_task = asyncio.create_task(service.handle_did_change(uri, "SELECT old"))
        await asyncio.sleep(0)  # let the older lint start

        # Newer change completes first
        newer_params = await service.handle_did_change(uri, "SELECT new")
        assert [d.message for d in newer_params.diagnostics] == ["new issue"]

        # Release the older lint
        gate.set()
        older_params = await older_task

        # Older result must have been discarded, cache holds only the newer entry
        history = diagnostics_cache.get_history(uri)
        assert len(history) == 1
        assert history[0].digest == compute_digest("SELECT new")
        assert [d.message for d in history[0].diagnostics] == ["new issue"]

        # Stale response falls back to the latest cached state
        assert [d.message for d in older_params.diagnostics] == ["new issue"]
        assert older_params.digest == compute_digest("SELECT new")

    @pytest.mark.asyncio
    async def test_empty_document_is_cached_with_no_diagnostics(self, service):
        params = await service.handle_did_open("file:///u6.sql", "")

        assert params.diagnostics == []
        latest = diagnostics_cache.get_latest("file:///u6.sql")
        assert latest is not None
        assert latest.diagnostics == []


class TestProcessRequestConcurrency:
    """
    Concurrency tests through the same process_request entrypoint the
    WebSocket handler invokes, using real JSON-RPC shaped requests.
    """

    @pytest.fixture
    def service(self):
        diagnostics_cache.clear_all()
        svc = LSPService()
        yield svc
        diagnostics_cache.clear_all()

    @staticmethod
    def _did_open(request_id: int, uri: str, text: str) -> LSPRequest:
        return LSPRequest(
            id=request_id,
            method="textDocument/didOpen",
            params={
                "textDocument": {"uri": uri, "languageId": "sql", "text": text}
            },
        )

    @staticmethod
    def _did_change(request_id: int, uri: str, text: str) -> LSPRequest:
        return LSPRequest(
            id=request_id,
            method="textDocument/didChange",
            params={
                "textDocument": {"uri": uri},
                "contentChanges": [{"text": text}],
            },
        )

    @pytest.mark.asyncio
    async def test_stale_check_completing_late_does_not_overwrite_newer(
        self, service, monkeypatch
    ):
        """
        Same-URI concurrent didChange: the older lint finishes after the
        newer one; its result must be discarded and must not overwrite the
        newer cached state.
        """
        uri = "file:///ws-flow-concurrent.sql"
        gate = asyncio.Event()

        async def fake_lint(text, dialect, timeout=None):
            if text == "SELECT old":
                # Older check is slow: it completes only after the gate opens
                await gate.wait()
                return [make_diagnostic(message="old issue")]
            if text == "SELECT new":
                return [make_diagnostic(message="new issue")]
            return []

        monkeypatch.setattr(linter_service, "lint", fake_lint)

        # Open document (fast path, no diagnostics)
        open_resp = await service.process_request(self._did_open(1, uri, "SELECT 0"))
        assert open_resp.result["sequence"] == 1
        assert open_resp.result["diagnostics"] == []

        # Older change starts its (slow) lint
        older_task = asyncio.create_task(
            service.process_request(self._did_change(2, uri, "SELECT old"))
        )
        await asyncio.sleep(0)  # ensure the older lint has started

        # Newer change completes first
        newer_resp = await service.process_request(
            self._did_change(3, uri, "SELECT new")
        )
        assert newer_resp.result["sequence"] == 3
        assert [d["message"] for d in newer_resp.result["diagnostics"]] == ["new issue"]
        assert newer_resp.result["digest"] == compute_digest("SELECT new")

        # Older lint finishes late
        gate.set()
        older_resp = await older_task

        # Cache holds only didOpen + the newer change; the stale result was discarded
        history = service.get_diagnostics_history(uri)
        assert len(history) == 2
        assert history[-1].digest == compute_digest("SELECT new")
        assert [d.message for d in history[-1].diagnostics] == ["new issue"]

        # The stale request's response falls back to the latest cached state
        assert [d["message"] for d in older_resp.result["diagnostics"]] == ["new issue"]
        assert older_resp.result["sequence"] == 3
        assert older_resp.result["digest"] == compute_digest("SELECT new")
