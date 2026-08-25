"""
Unit tests for the in-process diagnostics cache and history comparison.
Also covers concurrent-change handling in LSPService (stale results must not
overwrite newer ones).
"""
import asyncio
import hashlib
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from app.models import (
    Diagnostic,
    DiagnosticEntry,
    DiagnosticSeverity,
    Position,
    Range,
)
from app.services.diagnostics_cache import (
    DEFAULT_MAX_HISTORY,
    DiagnosticsCache,
    content_digest,
    diagnostic_fingerprint,
    diagnostics_cache,
)
from app.services.linter_service import linter_service as linter_svc
from app.services.lsp_service import LSPService


def make_diagnostic(
    line: int = 0,
    char: int = 0,
    code: str = "PRS",
    message: str = "test issue",
    severity: int = DiagnosticSeverity.ERROR,
) -> Diagnostic:
    """Create a diagnostic for tests."""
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


def make_entry(
    version: int,
    diagnostics=None,
    uri: str = "file:///cache-test.sql",
    dialect: str = "ansi",
    text: str = None,
    trigger: str = "didChange",
) -> DiagnosticEntry:
    """Create a diagnostics cache entry for tests."""
    text = text if text is not None else f"content-v{version}"
    return DiagnosticEntry(
        uri=uri,
        version=version,
        dialect=dialect,
        contentDigest=content_digest(text),
        timestamp=datetime.now(timezone.utc),
        diagnostics=diagnostics or [],
        trigger=trigger,
    )


class TestContentDigest:
    """Tests for document content digest."""

    def test_matches_sha256_hexdigest(self):
        text = "SELECT * FROM users"
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert content_digest(text) == expected

    def test_deterministic(self):
        assert content_digest("SELECT 1") == content_digest("SELECT 1")

    def test_different_content_different_digest(self):
        assert content_digest("SELECT 1") != content_digest("SELECT 2")

    def test_unicode_content(self):
        text = "-- 中文注释\nSELECT 1"
        expected = hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert content_digest(text) == expected


class TestDiagnosticFingerprint:
    """Tests for diagnostic identity used in comparisons."""

    def test_same_attributes_same_fingerprint(self):
        d1 = make_diagnostic(line=2, char=5, code="L010", message="x")
        d2 = make_diagnostic(line=2, char=5, code="L010", message="x")
        assert diagnostic_fingerprint(d1) == diagnostic_fingerprint(d2)

    def test_different_position_different_fingerprint(self):
        d1 = make_diagnostic(line=0, char=0, message="x")
        d2 = make_diagnostic(line=1, char=0, message="x")
        assert diagnostic_fingerprint(d1) != diagnostic_fingerprint(d2)

    def test_different_message_different_fingerprint(self):
        d1 = make_diagnostic(message="issue A")
        d2 = make_diagnostic(message="issue B")
        assert diagnostic_fingerprint(d1) != diagnostic_fingerprint(d2)


class TestDiagnosticsCache:
    """Tests for DiagnosticsCache."""

    @pytest.fixture
    def cache(self):
        """Create a fresh cache instance."""
        return DiagnosticsCache()

    def test_add_and_get_latest(self, cache):
        entry = make_entry(1, [make_diagnostic(message="a")])
        result = cache.add(entry)

        assert result is entry
        latest = cache.get_latest(entry.uri)
        assert latest is entry
        assert latest.version == 1
        assert latest.diagnostics[0].message == "a"

    def test_get_latest_unknown_uri_returns_none(self, cache):
        assert cache.get_latest("file:///missing.sql") is None

    def test_get_history_empty_for_unknown_uri(self, cache):
        assert cache.get_history("file:///missing.sql") == []

    def test_first_entry_has_no_comparison(self, cache):
        entry = make_entry(1, [make_diagnostic(message="a")])
        cache.add(entry)
        assert entry.comparison is None

    def test_history_ordered_newest_first(self, cache):
        uri = "file:///order.sql"
        for version in range(1, 4):
            cache.add(make_entry(version, uri=uri))

        history = cache.get_history(uri)
        assert [e.version for e in history] == [3, 2, 1]

    def test_history_capped_at_max_entries(self, cache):
        uri = "file:///capped.sql"
        for version in range(1, DEFAULT_MAX_HISTORY + 3):
            cache.add(make_entry(version, uri=uri))

        history = cache.get_history(uri)
        assert len(history) == DEFAULT_MAX_HISTORY
        # Newest entry retained
        assert history[0].version == DEFAULT_MAX_HISTORY + 2
        # Oldest entries evicted
        assert history[-1].version == 3
        assert cache.history_size(uri) == DEFAULT_MAX_HISTORY

    def test_custom_max_history(self):
        cache = DiagnosticsCache(max_history_per_uri=2)
        uri = "file:///small.sql"
        cache.add(make_entry(1, uri=uri))
        cache.add(make_entry(2, uri=uri))
        cache.add(make_entry(3, uri=uri))

        history = cache.get_history(uri)
        assert [e.version for e in history] == [3, 2]

    def test_entries_isolated_per_uri(self, cache):
        cache.add(make_entry(1, uri="file:///a.sql"))
        cache.add(make_entry(1, uri="file:///b.sql"))

        assert cache.history_size("file:///a.sql") == 1
        assert cache.history_size("file:///b.sql") == 1
        assert cache.get_latest("file:///a.sql").uri == "file:///a.sql"

    def test_clear_removes_entries(self, cache):
        uri = "file:///clear.sql"
        cache.add(make_entry(1, uri=uri))
        cache.clear(uri)

        assert cache.get_latest(uri) is None
        assert cache.get_history(uri) == []

    def test_clear_unknown_uri_is_noop(self, cache):
        cache.clear("file:///never-existed.sql")

    def test_clear_all_removes_everything(self, cache):
        cache.add(make_entry(1, uri="file:///a.sql"))
        cache.add(make_entry(2, uri="file:///b.sql"))
        cache.clear_all()

        assert cache.get_history("file:///a.sql") == []
        assert cache.get_history("file:///b.sql") == []

    def test_entry_records_dialect_and_digest(self, cache):
        entry = make_entry(1, dialect="sparksql", text="SELECT 1")
        cache.add(entry)

        latest = cache.get_latest(entry.uri)
        assert latest.dialect == "sparksql"
        assert latest.contentDigest == content_digest("SELECT 1")
        assert latest.timestamp is not None
        assert latest.timestamp.tzinfo is not None

    def test_entry_records_trigger(self, cache):
        entry = make_entry(1, trigger="didOpen")
        cache.add(entry)
        assert cache.get_latest(entry.uri).trigger == "didOpen"


class TestDiagnosticsComparison:
    """Tests for added/removed/persisting comparison."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache()

    def test_all_added_on_second_run(self, cache):
        uri = "file:///diff.sql"
        cache.add(make_entry(1, diagnostics=[], uri=uri))
        entry2 = cache.add(
            make_entry(2, diagnostics=[make_diagnostic(message="new issue")], uri=uri)
        )

        comparison = entry2.comparison
        assert comparison is not None
        assert len(comparison.added) == 1
        assert comparison.added[0].message == "new issue"
        assert len(comparison.removed) == 0
        assert len(comparison.persisting) == 0
        assert comparison.previousVersion == 1
        assert comparison.previousContentDigest is not None
        assert comparison.previousTimestamp is not None

    def test_all_removed_when_issues_fixed(self, cache):
        uri = "file:///diff.sql"
        cache.add(
            make_entry(1, diagnostics=[make_diagnostic(message="old issue")], uri=uri)
        )
        entry2 = cache.add(make_entry(2, diagnostics=[], uri=uri))

        comparison = entry2.comparison
        assert len(comparison.removed) == 1
        assert comparison.removed[0].message == "old issue"
        assert len(comparison.added) == 0
        assert len(comparison.persisting) == 0

    def test_persisting_issues_detected(self, cache):
        uri = "file:///diff.sql"
        shared = make_diagnostic(line=0, char=0, code="PRS", message="same issue")
        cache.add(make_entry(1, diagnostics=[shared], uri=uri))
        entry2 = cache.add(make_entry(2, diagnostics=[shared], uri=uri))

        comparison = entry2.comparison
        assert len(comparison.persisting) == 1
        assert comparison.persisting[0].message == "same issue"
        assert len(comparison.added) == 0
        assert len(comparison.removed) == 0

    def test_mixed_added_removed_persisting(self, cache):
        uri = "file:///diff.sql"
        keep = make_diagnostic(line=0, char=0, code="PRS", message="keep")
        gone = make_diagnostic(line=1, char=0, code="L010", message="gone")
        born = make_diagnostic(line=2, char=0, code="AM01", message="born")

        cache.add(make_entry(1, diagnostics=[keep, gone], uri=uri))
        entry2 = cache.add(make_entry(2, diagnostics=[keep, born], uri=uri))

        comparison = entry2.comparison
        assert [d.message for d in comparison.added] == ["born"]
        assert [d.message for d in comparison.removed] == ["gone"]
        assert [d.message for d in comparison.persisting] == ["keep"]

    def test_same_code_different_position_counts_as_changed(self, cache):
        uri = "file:///diff.sql"
        cache.add(
            make_entry(1, diagnostics=[make_diagnostic(line=0, char=0, message="x")], uri=uri)
        )
        entry2 = cache.add(
            make_entry(2, diagnostics=[make_diagnostic(line=5, char=0, message="x")], uri=uri)
        )

        comparison = entry2.comparison
        assert len(comparison.added) == 1
        assert len(comparison.removed) == 1
        assert len(comparison.persisting) == 0

    def test_comparison_always_against_most_recent_entry(self, cache):
        uri = "file:///diff.sql"
        cache.add(make_entry(1, diagnostics=[make_diagnostic(message="a")], uri=uri))
        cache.add(make_entry(2, diagnostics=[make_diagnostic(message="b")], uri=uri))
        entry3 = cache.add(make_entry(3, diagnostics=[make_diagnostic(message="c")], uri=uri))

        assert entry3.comparison.previousVersion == 2
        assert [d.message for d in entry3.comparison.removed] == ["b"]


class TestStaleResultGuard:
    """Tests ensuring older async results cannot overwrite newer ones."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache()

    def test_stale_entry_rejected(self, cache):
        uri = "file:///stale.sql"
        v2 = make_entry(2, diagnostics=[make_diagnostic(message="new")], uri=uri)
        v1 = make_entry(1, diagnostics=[make_diagnostic(message="old")], uri=uri)

        assert cache.add(v2) is v2
        # Older version arriving late must be rejected
        assert cache.add(v1) is None

        latest = cache.get_latest(uri)
        assert latest.version == 2
        assert latest.diagnostics[0].message == "new"
        assert cache.history_size(uri) == 1

    def test_same_version_can_recommit(self, cache):
        uri = "file:///same.sql"
        first = make_entry(1, diagnostics=[make_diagnostic(message="a")], uri=uri)
        second = make_entry(1, diagnostics=[make_diagnostic(message="b")], uri=uri)

        cache.add(first)
        result = cache.add(second)
        assert result is second
        assert cache.get_latest(uri).diagnostics[0].message == "b"

    def test_newer_version_after_stale_commits_normally(self, cache):
        uri = "file:///stale.sql"
        cache.add(make_entry(2, uri=uri))
        assert cache.add(make_entry(1, uri=uri)) is None
        v3 = cache.add(make_entry(3, uri=uri))
        assert v3 is not None
        assert cache.get_latest(uri).version == 3


class TestConcurrentChanges:
    """Integration-level tests for concurrent didChange handling in LSPService."""

    @pytest.mark.asyncio
    async def test_older_async_check_does_not_overwrite_newer_result(self):
        service = LSPService()
        uri = "file:///concurrent-lsp.sql"
        diagnostics_cache.clear(uri)

        old_diag = make_diagnostic(code="PRS", message="old content issue")
        new_diag = make_diagnostic(code="PRS", message="new content issue")

        async def fake_lint(sql, dialect="ansi", timeout=None):
            # The older content's lint finishes much later
            if "OLD" in sql:
                await asyncio.sleep(0.2)
                return [old_diag]
            await asyncio.sleep(0.02)
            return [new_diag]

        with patch.object(linter_svc, "lint", fake_lint):
            old_task = asyncio.ensure_future(
                service.handle_did_change(uri, "SELECT OLD")
            )
            # Let the older check start first
            await asyncio.sleep(0.05)
            new_task = asyncio.ensure_future(
                service.handle_did_change(uri, "SELECT NEW")
            )

            old_entry, new_entry = await asyncio.gather(old_task, new_task)

        latest = diagnostics_cache.get_latest(uri)
        try:
            # The newest content must win in the cache
            assert latest is not None
            assert latest.version == 2
            assert latest.contentDigest == content_digest("SELECT NEW")
            assert latest.diagnostics[0].message == "new content issue"
            # The stale run must not have been cached
            assert diagnostics_cache.history_size(uri) == 1
            # Both calls observe the newest state (never the stale one)
            assert old_entry.version == 2
            assert new_entry.version == 2
            assert old_entry.diagnostics[0].message == "new content issue"
        finally:
            diagnostics_cache.clear(uri)

    @pytest.mark.asyncio
    async def test_versions_increase_monotonically_per_uri(self):
        service = LSPService()
        uri = "file:///version-monotonic.sql"
        diagnostics_cache.clear(uri)

        async def fake_lint(sql, dialect="ansi", timeout=None):
            return []

        with patch.object(linter_svc, "lint", fake_lint):
            entry1 = await service.handle_did_open(uri, "SELECT 1\n")
            entry2 = await service.handle_did_change(uri, "SELECT 2\n")
            entry3 = await service.handle_did_change(uri, "SELECT 3\n")

        try:
            assert [e.version for e in (entry1, entry2, entry3)] == [1, 2, 3]
            assert entry1.trigger == "didOpen"
            assert entry2.trigger == "didChange"
        finally:
            diagnostics_cache.clear(uri)

    @pytest.mark.asyncio
    async def test_did_close_clears_cache_and_versions(self):
        service = LSPService()
        uri = "file:///close-clears.sql"
        diagnostics_cache.clear(uri)

        async def fake_lint(sql, dialect="ansi", timeout=None):
            return [make_diagnostic(message="x")]

        with patch.object(linter_svc, "lint", fake_lint):
            await service.handle_did_open(uri, "BROKEN")
            assert diagnostics_cache.history_size(uri) == 1

            await service.handle_did_close(uri)

        assert diagnostics_cache.get_latest(uri) is None


class TestSessionGenerationGuard:
    """Tests for the session-generation guard in the cache itself."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache()

    def test_clear_bumps_generation(self, cache):
        uri = "file:///gen.sql"
        before = cache.current_generation(uri)

        cache.clear(uri)

        assert cache.current_generation(uri) == before + 1

    def test_bump_generation_increments_without_clearing(self, cache):
        uri = "file:///gen.sql"
        cache.add(make_entry(1, uri=uri))
        before = cache.current_generation(uri)

        new_generation = cache.bump_generation(uri)

        assert new_generation == before + 1
        # bump_generation (didOpen) keeps history; clear (didClose) drops it
        assert cache.history_size(uri) == 1

    def test_entry_from_closed_session_rejected_even_with_higher_version(self, cache):
        """
        Regression: after close/reopen the version counter restarts, so an
        old-session result carrying a higher version number must still be
        rejected via the generation guard.
        """
        uri = "file:///gen-stale.sql"
        old_generation = cache.current_generation(uri)
        cache.add(
            make_entry(5, diagnostics=[make_diagnostic(message="old")], uri=uri),
            generation=old_generation,
        )

        # Session ends (didClose) and a new session commits a result
        cache.clear(uri)
        new_generation = cache.current_generation(uri)
        cache.add(
            make_entry(1, diagnostics=[make_diagnostic(message="new")], uri=uri),
            generation=new_generation,
        )

        # The old-session run finishes last, presenting the stale generation
        stale = cache.add(
            make_entry(6, diagnostics=[make_diagnostic(message="stale")], uri=uri),
            generation=old_generation,
        )

        assert stale is None
        latest = cache.get_latest(uri)
        assert latest.version == 1
        assert latest.diagnostics[0].message == "new"
        assert cache.history_size(uri) == 1

    def test_old_generation_rejected_into_empty_cache_after_clear(self, cache):
        """A stale result arriving before any new commit must not seed history."""
        uri = "file:///gen-empty.sql"
        old_generation = cache.current_generation(uri)
        cache.add(make_entry(3, uri=uri), generation=old_generation)
        cache.clear(uri)

        stale = cache.add(make_entry(9, uri=uri), generation=old_generation)

        assert stale is None
        assert cache.get_latest(uri) is None
        assert cache.history_size(uri) == 0

    def test_current_generation_entries_still_accepted(self, cache):
        uri = "file:///gen-ok.sql"
        generation = cache.current_generation(uri)

        assert cache.add(make_entry(1, uri=uri), generation=generation) is not None
        assert cache.add(make_entry(2, uri=uri), generation=generation) is not None
        assert cache.history_size(uri) == 2


class TestSessionReopen:
    """
    Regression tests for close/reopen while an async check is in flight.

    An older session's lint must permanently die on close: it can neither
    overwrite the reopened document's diagnostics nor enter its history,
    regardless of whether the stale run finishes before or after the new
    session's result.
    """

    @pytest.mark.asyncio
    async def test_old_check_finishing_last_after_reopen_never_overwrites(self):
        service = LSPService()
        uri = "file:///reopen-last.sql"
        diagnostics_cache.clear(uri)

        old_diag = make_diagnostic(code="PRS", message="OLD session issue")
        new_diag = make_diagnostic(code="PRS", message="NEW session issue")

        old_started = asyncio.Event()
        old_release = asyncio.Event()
        new_release = asyncio.Event()

        async def fake_lint(sql, dialect="ansi", timeout=None):
            if "OLD" in sql:
                old_started.set()
                await old_release.wait()
                return [old_diag]
            await new_release.wait()
            return [new_diag]

        with patch.object(linter_svc, "lint", fake_lint):
            old_task = asyncio.ensure_future(
                service.handle_did_open(uri, "SELECT OLD")
            )
            await old_started.wait()

            # Close the document while the old check is still running
            await service.handle_did_close(uri)

            # Reopen the same URI with different content
            new_task = asyncio.ensure_future(
                service.handle_did_open(uri, "SELECT NEW")
            )
            await asyncio.sleep(0.05)  # let the new session's lint start

            # New session's check completes first
            new_release.set()
            new_entry = await new_task

            # The stale old-session check completes last
            old_release.set()
            old_entry = await old_task

        try:
            latest = diagnostics_cache.get_latest(uri)

            # Latest diagnostics, digest and version belong to the new session
            assert latest is not None
            assert latest.version == 1
            assert latest.contentDigest == content_digest("SELECT NEW")
            assert latest.diagnostics[0].message == "NEW session issue"

            # History contains only the reopened document's result
            history = diagnostics_cache.get_history(uri)
            assert len(history) == 1
            assert history[0].contentDigest == content_digest("SELECT NEW")
            assert all(
                "OLD" not in (d.message for d in e.diagnostics)
                for e in history
            )

            # Both calls observe the new session's state, never the stale one
            assert new_entry.contentDigest == content_digest("SELECT NEW")
            assert old_entry.contentDigest == content_digest("SELECT NEW")
            assert old_entry.diagnostics[0].message == "NEW session issue"
        finally:
            diagnostics_cache.clear(uri)

    @pytest.mark.asyncio
    async def test_old_check_finishing_first_after_reopen_never_enters_history(self):
        service = LSPService()
        uri = "file:///reopen-first.sql"
        diagnostics_cache.clear(uri)

        old_diag = make_diagnostic(code="PRS", message="OLD session issue")
        new_diag = make_diagnostic(code="PRS", message="NEW session issue")

        old_started = asyncio.Event()
        old_release = asyncio.Event()
        new_started = asyncio.Event()
        new_release = asyncio.Event()

        async def fake_lint(sql, dialect="ansi", timeout=None):
            if "OLD" in sql:
                old_started.set()
                await old_release.wait()
                return [old_diag]
            new_started.set()
            await new_release.wait()
            return [new_diag]

        with patch.object(linter_svc, "lint", fake_lint):
            old_task = asyncio.ensure_future(
                service.handle_did_open(uri, "SELECT OLD")
            )
            await old_started.wait()

            await service.handle_did_close(uri)

            new_task = asyncio.ensure_future(
                service.handle_did_open(uri, "SELECT NEW")
            )
            await new_started.wait()

            # The stale old-session check finishes BEFORE the new one, with
            # the cache empty — it must not seed the new session's history.
            old_release.set()
            old_entry = await old_task
            assert diagnostics_cache.get_latest(uri) is None

            new_release.set()
            new_entry = await new_task

        try:
            latest = diagnostics_cache.get_latest(uri)
            assert latest is not None
            assert latest.contentDigest == content_digest("SELECT NEW")
            assert latest.diagnostics[0].message == "NEW session issue"

            history = diagnostics_cache.get_history(uri)
            assert len(history) == 1
            assert history[0].contentDigest == content_digest("SELECT NEW")

            # The stale run's transient response is never committed.
            assert old_entry.contentDigest == content_digest("SELECT OLD")
            assert new_entry.contentDigest == content_digest("SELECT NEW")
        finally:
            diagnostics_cache.clear(uri)

    @pytest.mark.asyncio
    async def test_reopen_without_close_also_invalidates_inflight_check(self):
        """didOpen on its own starts a new session (defensive reopen path)."""
        service = LSPService()
        uri = "file:///reopen-noclose.sql"
        diagnostics_cache.clear(uri)

        first_diag = make_diagnostic(code="PRS", message="first open issue")
        second_diag = make_diagnostic(code="PRS", message="second open issue")

        first_started = asyncio.Event()
        first_release = asyncio.Event()
        second_release = asyncio.Event()

        async def fake_lint(sql, dialect="ansi", timeout=None):
            if "FIRST" in sql:
                first_started.set()
                await first_release.wait()
                return [first_diag]
            await second_release.wait()
            return [second_diag]

        with patch.object(linter_svc, "lint", fake_lint):
            first_task = asyncio.ensure_future(
                service.handle_did_open(uri, "SELECT FIRST")
            )
            await first_started.wait()

            # Re-open without an explicit didClose
            second_task = asyncio.ensure_future(
                service.handle_did_open(uri, "SELECT SECOND")
            )
            await asyncio.sleep(0.05)

            second_release.set()
            await second_task

            first_release.set()
            await first_task

        try:
            latest = diagnostics_cache.get_latest(uri)
            assert latest is not None
            assert latest.contentDigest == content_digest("SELECT SECOND")
            assert latest.diagnostics[0].message == "second open issue"
            # The first open's stale result must not appear in history
            history = diagnostics_cache.get_history(uri)
            assert all(
                e.contentDigest != content_digest("SELECT FIRST") for e in history
            )
        finally:
            diagnostics_cache.clear(uri)
