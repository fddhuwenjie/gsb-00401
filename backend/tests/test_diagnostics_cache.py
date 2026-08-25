"""
Unit tests for the in-process diagnostics cache and history comparison,
plus concurrency behaviour of the LSP service around out-of-order lints.
"""
import asyncio

import pytest

from app.services.diagnostics_cache import (
    DiagnosticsCache,
    compute_content_digest,
    diagnostic_fingerprint,
)
from app.models import Diagnostic, DiagnosticSeverity, Position, Range


def make_diagnostic(
    line: int = 0,
    char: int = 0,
    code: str = "L001",
    message: str = "issue",
    severity: DiagnosticSeverity = DiagnosticSeverity.WARNING,
) -> Diagnostic:
    """Helper to build a diagnostic."""
    return Diagnostic(
        range=Range(
            start=Position(line=line, character=char),
            end=Position(line=line, character=char + 1),
        ),
        severity=severity,
        code=code,
        source="sqlfluff",
        message=message,
    )


class TestFingerprint:
    """Tests for diagnostic fingerprinting."""

    def test_identical_diagnostics_have_same_fingerprint(self):
        a = make_diagnostic()
        b = make_diagnostic()
        assert diagnostic_fingerprint(a) == diagnostic_fingerprint(b)

    def test_different_position_changes_fingerprint(self):
        a = make_diagnostic(line=0)
        b = make_diagnostic(line=1)
        assert diagnostic_fingerprint(a) != diagnostic_fingerprint(b)

    def test_different_code_changes_fingerprint(self):
        a = make_diagnostic(code="L001")
        b = make_diagnostic(code="L002")
        assert diagnostic_fingerprint(a) != diagnostic_fingerprint(b)

    def test_content_digest_is_stable_and_short(self):
        d1 = compute_content_digest("SELECT 1")
        d2 = compute_content_digest("SELECT 1")
        d3 = compute_content_digest("SELECT 2")
        assert d1 == d2
        assert d1 != d3
        assert len(d1) == 16


class TestDiagnosticsCache:
    """Tests for the DiagnosticsCache storage and history."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache(max_history=10)

    def test_store_and_latest(self, cache):
        seq = cache.next_sequence()
        snapshot = cache.store(
            "file:///a.sql", "ansi", "digest1", [make_diagnostic()], seq
        )
        assert snapshot is not None
        latest = cache.latest("file:///a.sql")
        assert latest is not None
        assert latest.sequence == seq
        assert len(latest.diagnostics) == 1

    def test_history_keeps_only_last_10(self, cache):
        uri = "file:///a.sql"
        for i in range(15):
            seq = cache.next_sequence()
            cache.store(uri, "ansi", f"d{i}", [make_diagnostic(line=i)], seq)

        history = cache.history(uri)
        assert len(history) == 10
        # Oldest kept snapshot should be the 6th stored (index 5).
        assert history[0].content_digest == "d5"
        assert history[-1].content_digest == "d14"

    def test_stale_sequence_is_rejected(self, cache):
        uri = "file:///a.sql"
        seq1 = cache.next_sequence()
        seq2 = cache.next_sequence()
        # Store the newer sequence first.
        assert cache.store(uri, "ansi", "d2", [make_diagnostic()], seq2) is not None
        # The older sequence must be rejected so it can't overwrite.
        assert cache.store(uri, "ansi", "d1", [], seq1) is None
        latest = cache.latest(uri)
        assert latest.sequence == seq2
        assert latest.content_digest == "d2"

    def test_equal_sequence_is_rejected(self, cache):
        uri = "file:///a.sql"
        seq = cache.next_sequence()
        assert cache.store(uri, "ansi", "d1", [make_diagnostic()], seq) is not None
        assert cache.store(uri, "ansi", "d1b", [], seq) is None

    def test_clear_removes_uri(self, cache):
        uri = "file:///a.sql"
        cache.store(uri, "ansi", "d1", [make_diagnostic()], cache.next_sequence())
        cache.clear(uri)
        assert cache.latest(uri) is None
        assert cache.history(uri) == []


class TestComparison:
    """Tests for added/removed/persisted comparison logic."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache(max_history=10)

    def test_first_snapshot_has_no_previous(self, cache):
        uri = "file:///a.sql"
        cache.store(uri, "ansi", "d1", [make_diagnostic()], cache.next_sequence())
        comparison = cache.compare_with_previous(uri)
        assert comparison.has_previous is False
        assert len(comparison.added) == 1
        assert comparison.removed == []
        assert comparison.persisted == []

    def test_added_removed_persisted(self, cache):
        uri = "file:///a.sql"
        # Version 1: issues A and B
        a = make_diagnostic(line=0, code="A", message="a")
        b = make_diagnostic(line=1, code="B", message="b")
        cache.store(uri, "ansi", "d1", [a, b], cache.next_sequence())

        # Version 2: issue B stays, A is gone, C is new
        b2 = make_diagnostic(line=1, code="B", message="b")
        c = make_diagnostic(line=2, code="C", message="c")
        cache.store(uri, "ansi", "d2", [b2, c], cache.next_sequence())

        comparison = cache.compare_with_previous(uri)
        assert comparison.has_previous is True
        added_codes = {d.code for d in comparison.added}
        removed_codes = {d.code for d in comparison.removed}
        persisted_codes = {d.code for d in comparison.persisted}
        assert added_codes == {"C"}
        assert removed_codes == {"A"}
        assert persisted_codes == {"B"}
        assert comparison.previous_created_at is not None

    def test_empty_comparison_for_unknown_uri(self, cache):
        comparison = cache.compare_with_previous("file:///missing.sql")
        assert comparison.has_previous is False
        assert comparison.added == []


class TestLSPServiceConcurrency:
    """Tests that older async lints cannot overwrite newer results."""

    @pytest.fixture
    def service(self):
        from app.services.lsp_service import LSPService
        svc = LSPService()
        # Isolate the shared cache singleton for this test.
        from app.services.diagnostics_cache import diagnostics_cache
        diagnostics_cache.reset()
        yield svc
        diagnostics_cache.reset()

    @pytest.mark.asyncio
    async def test_older_lint_does_not_overwrite_newer(self, service, monkeypatch):
        """
        Simulate two overlapping changes for the same URI where the older
        change's lint finishes *after* the newer change's lint.
        """
        uri = "file:///concurrent.sql"

        # Control lint timing: the first (older) call sleeps longer.
        call_order = {"n": 0}

        async def fake_lint(sql, dialect="ansi", timeout=None):
            call_order["n"] += 1
            if call_order["n"] == 1:
                # Older change: slow, returns 2 diagnostics
                await asyncio.sleep(0.2)
                return [make_diagnostic(line=0, code="OLD")]
            else:
                # Newer change: fast, returns 1 diagnostic
                await asyncio.sleep(0.01)
                return [make_diagnostic(line=5, code="NEW")]

        from app.services.linter_service import linter_service
        monkeypatch.setattr(linter_service, "lint", fake_lint)

        # Fire the older change, then the newer change, concurrently.
        old_task = asyncio.create_task(service.handle_did_change(uri, "old text"))
        # Ensure old_task allocates its sequence first.
        await asyncio.sleep(0.01)
        new_task = asyncio.create_task(service.handle_did_change(uri, "new text"))

        old_result, new_result = await asyncio.gather(old_task, new_task)

        # The newer change should be the one persisted as latest.
        from app.services.diagnostics_cache import diagnostics_cache
        latest = diagnostics_cache.latest(uri)
        assert latest is not None
        assert latest.diagnostics[0].code == "NEW"

        # The older (slow) lint must return the freshest cached snapshot,
        # not its own stale result.
        assert new_result.diagnostics[0].code == "NEW"
        assert old_result.diagnostics[0].code == "NEW"

    @pytest.mark.asyncio
    async def test_history_accumulates_across_changes(self, service, monkeypatch):
        uri = "file:///hist.sql"

        async def fake_lint(sql, dialect="ansi", timeout=None):
            return [make_diagnostic(message=sql)]

        from app.services.linter_service import linter_service
        monkeypatch.setattr(linter_service, "lint", fake_lint)

        await service.handle_did_open(uri, "SELECT 1")
        await service.handle_did_change(uri, "SELECT 2")
        await service.handle_did_change(uri, "SELECT 3")

        from app.services.diagnostics_cache import diagnostics_cache
        history = diagnostics_cache.history(uri)
        assert len(history) == 3
        # Sequences are strictly increasing.
        seqs = [s.sequence for s in history]
        assert seqs == sorted(seqs)
