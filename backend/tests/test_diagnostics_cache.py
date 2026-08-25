"""
Unit tests for the in-process DiagnosticsCache and LSPService version-based
staleness handling.
"""
import asyncio

import pytest
from unittest.mock import patch

from app.models import Diagnostic, DiagnosticSeverity, Position, Range
from app.services.diagnostics_cache import DiagnosticsCache
from app.services.linter_service import linter_service
from app.services.lsp_service import LSPService


def make_diagnostic(
    line: int = 0,
    character: int = 0,
    message: str = "test issue",
    code: str = "PRS001",
    severity: DiagnosticSeverity = DiagnosticSeverity.ERROR,
) -> Diagnostic:
    return Diagnostic(
        range=Range(
            start=Position(line=line, character=character),
            end=Position(line=line, character=character + 1),
        ),
        severity=severity,
        code=code,
        source="sqlfluff",
        message=message,
    )


class TestDiagnosticsCache:
    """Tests for DiagnosticsCache."""

    @pytest.fixture
    def cache(self):
        return DiagnosticsCache(max_history=10)

    @pytest.mark.asyncio
    async def test_content_hash_is_stable(self, cache):
        """Identical text produces the same hash; different text differs."""
        h1 = DiagnosticsCache.content_hash("SELECT 1")
        h2 = DiagnosticsCache.content_hash("SELECT 1")
        h3 = DiagnosticsCache.content_hash("SELECT 2")
        assert h1 == h2
        assert h1 != h3
        assert len(h1) == 64  # SHA-256 hex length

    @pytest.mark.asyncio
    async def test_first_entry_comparison_is_all_added(self, cache):
        """The first cached version reports every diagnostic as added."""
        diags = [make_diagnostic(message="a"), make_diagnostic(line=1, message="b")]
        entry, comparison = await cache.add_and_compare(
            "file:///t.sql", "ansi", "SELECT 1", 1, diags
        )

        assert entry["version"] == 1
        assert entry["content_hash"] == DiagnosticsCache.content_hash("SELECT 1")
        assert "timestamp" in entry
        assert len(comparison["added"]) == 2
        assert comparison["removed"] == []
        assert comparison["persisting"] == []

    @pytest.mark.asyncio
    async def test_comparison_added_removed_persisting(self, cache):
        """A second version diffs correctly against the previous one."""
        d_persist = make_diagnostic(line=0, message="persist")
        d_removed = make_diagnostic(line=1, message="removed")
        d_added = make_diagnostic(line=2, message="added")

        await cache.add_and_compare(
            "file:///t.sql", "ansi", "v1", 1, [d_persist, d_removed]
        )
        _, comparison = await cache.add_and_compare(
            "file:///t.sql", "ansi", "v2", 2, [d_persist, d_added]
        )

        added_msgs = [d.message for d in comparison["added"]]
        removed_msgs = [d.message for d in comparison["removed"]]
        persist_msgs = [d.message for d in comparison["persisting"]]

        assert added_msgs == ["added"]
        assert removed_msgs == ["removed"]
        assert persist_msgs == ["persist"]

    @pytest.mark.asyncio
    async def test_history_is_newest_first_and_capped(self, cache):
        """At most max_history entries are retained, returned newest-first."""
        small_cache = DiagnosticsCache(max_history=3)
        for version in range(1, 6):
            await small_cache.add_and_compare(
                "file:///t.sql", "ansi", f"text-{version}", version,
                [make_diagnostic(message=f"issue-{version}")],
            )

        history = small_cache.get_history("file:///t.sql", "ansi")
        assert len(history) == 3
        assert [h["version"] for h in history] == [5, 4, 3]
        assert all(h["content_hash"] for h in history)

    @pytest.mark.asyncio
    async def test_separate_history_per_uri_and_dialect(self, cache):
        """URI and dialect form independent cache buckets."""
        await cache.add_and_compare(
            "file:///a.sql", "ansi", "x", 1, [make_diagnostic(message="a")]
        )
        await cache.add_and_compare(
            "file:///b.sql", "ansi", "x", 1, [make_diagnostic(message="b")]
        )
        await cache.add_and_compare(
            "file:///a.sql", "sparksql", "x", 1, [make_diagnostic(message="c")]
        )

        assert cache.get_history("file:///a.sql", "ansi")[0]["diagnostics"][0].message == "a"
        assert cache.get_history("file:///b.sql", "ansi")[0]["diagnostics"][0].message == "b"
        assert cache.get_history("file:///a.sql", "sparksql")[0]["diagnostics"][0].message == "c"

    @pytest.mark.asyncio
    async def test_get_latest_with_comparison(self, cache):
        """Latest entry is returned with a diff against its predecessor."""
        d1 = make_diagnostic(message="one")
        d2 = make_diagnostic(message="two")
        await cache.add_and_compare("file:///t.sql", "ansi", "v1", 1, [d1])
        await cache.add_and_compare("file:///t.sql", "ansi", "v2", 2, [d1, d2])

        entry, comparison = cache.get_latest_with_comparison("file:///t.sql", "ansi")
        assert entry["version"] == 2
        assert len(comparison["added"]) == 1
        assert comparison["added"][0].message == "two"

    @pytest.mark.asyncio
    async def test_get_latest_with_comparison_empty(self, cache):
        """No history yields (None, None)."""
        entry, comparison = cache.get_latest_with_comparison("file:///missing.sql", "ansi")
        assert entry is None
        assert comparison is None

    @pytest.mark.asyncio
    async def test_clear_uri_removes_all_dialects(self, cache):
        """Closing a document clears its cache across dialects."""
        await cache.add_and_compare("file:///t.sql", "ansi", "x", 1, [])
        await cache.add_and_compare("file:///t.sql", "hive", "x", 1, [])
        await cache.add_and_compare("file:///other.sql", "ansi", "x", 1, [])

        removed = cache.clear_uri("file:///t.sql")
        assert removed == 2
        assert cache.get_history("file:///t.sql", "ansi") == []
        assert cache.get_history("file:///t.sql", "hive") == []
        assert len(cache.get_history("file:///other.sql", "ansi")) == 1


class TestLSPServiceStaleness:
    """Tests for concurrent-change staleness protection."""

    @pytest.fixture
    def service(self):
        return LSPService(cache=DiagnosticsCache(max_history=10))

    @pytest.mark.asyncio
    async def test_older_lint_does_not_overwrite_newer_result(self, service):
        """
        When two changes for the same URI race, the slower (older version)
        lint must not overwrite the cache entry created by the newer version.
        """
        uri = "file:///race.sql"

        async def fake_lint(text: str, dialect: str):
            # Version 1 lints slowly, version 2 lints quickly.
            if "v1" in text:
                await asyncio.sleep(0.15)
                return [make_diagnostic(message="stale-old-issue")]
            await asyncio.sleep(0.02)
            return [make_diagnostic(message="fresh-new-issue")]

        with patch.object(linter_service, "lint", side_effect=fake_lint):
            # Launch both without awaiting so they overlap.
            task_old = asyncio.create_task(
                service.handle_did_change(uri, "SELECT v1")
            )
            # Let the first coroutine register version 1 and reach its await.
            await asyncio.sleep(0.01)
            task_new = asyncio.create_task(
                service.handle_did_change(uri, "SELECT v2")
            )

            result_old = await task_old
            result_new = await task_new

        # The newer result reflects the fresh diagnostics.
        assert result_new["version"] == 2
        assert result_new["diagnostics"][0]["message"] == "fresh-new-issue"

        # The stale response must NOT have persisted the old diagnostics.
        latest, _ = service._cache.get_latest_with_comparison(uri, "ansi")
        assert latest["version"] == 2
        assert latest["diagnostics"][0].message == "fresh-new-issue"

        # The older request still returns current (newer) cached state rather
        # than its own stale diagnostics.
        assert result_old["version"] == 2
        assert all(d["message"] != "stale-old-issue" for d in result_old["diagnostics"])

    @pytest.mark.asyncio
    async def test_versions_increment_per_uri(self, service):
        """Version counters are independent per URI and monotonic."""
        with patch.object(linter_service, "lint", return_value=[]):
            r1 = await service.handle_did_open("file:///a.sql", "SELECT 1")
            r2 = await service.handle_did_change("file:///a.sql", "SELECT 2")
            r3 = await service.handle_did_open("file:///b.sql", "SELECT 3")

        assert r1["version"] == 1
        assert r2["version"] == 2
        assert r3["version"] == 1

    @pytest.mark.asyncio
    async def test_did_close_clears_cache_and_version(self, service):
        """Closing a document resets its version and clears history."""
        with patch.object(linter_service, "lint", return_value=[]):
            await service.handle_did_open("file:///t.sql", "SELECT 1")
            await service.handle_did_change("file:///t.sql", "SELECT 2")
            assert service._versions["file:///t.sql"] == 2

            await service.handle_did_close("file:///t.sql")

            assert "file:///t.sql" not in service._versions
            assert service._cache.get_history("file:///t.sql", "ansi") == []

            # Re-opening restarts the version at 1.
            result = await service.handle_did_open("file:///t.sql", "SELECT 3")
            assert result["version"] == 1

    @pytest.mark.asyncio
    async def test_session_generation_increments_on_open_and_close(self, service):
        """The session generation is bumped on every didOpen and didClose."""
        uri = "file:///gen.sql"
        with patch.object(linter_service, "lint", return_value=[]):
            assert service._current_generation(uri) == 0

            await service.handle_did_open(uri, "SELECT 1")
            assert service._current_generation(uri) == 1

            await service.handle_did_close(uri)
            # Generation is retained (not popped) and bumped so in-flight lints
            # from the closed session are detectable as stale.
            assert service._current_generation(uri) == 2

            await service.handle_did_open(uri, "SELECT 2")
            assert service._current_generation(uri) == 3

    @pytest.mark.asyncio
    async def test_lint_completing_after_close_is_discarded(self, service):
        """A lint that finishes after didClose must not be cached or returned."""
        uri = "file:///close-race.sql"

        async def slow_lint(text: str, dialect: str):
            await asyncio.sleep(0.1)
            return [make_diagnostic(message="should-be-discarded")]

        with patch.object(linter_service, "lint", side_effect=slow_lint):
            open_task = asyncio.create_task(
                service.handle_did_open(uri, "SELECT 1")
            )
            # Let the open reach its lint await, then close the document.
            await asyncio.sleep(0.02)
            await service.handle_did_close(uri)

            result = await open_task

        # The stale lint must not surface its diagnostics.
        assert all(
            d["message"] != "should-be-discarded" for d in result["diagnostics"]
        )
        assert result["diagnostics"] == []
        # Nothing was persisted for the closed document.
        assert service._cache.get_history(uri, "ansi") == []

    @pytest.mark.asyncio
    async def test_stale_lint_from_previous_session_does_not_overwrite_reopen(
        self, service
    ):
        """
        Regression test for the close/reopen race.

        didOpen starts a slow lint; didClose fires (resetting the version to
        be restarted at 1); re-didOpen starts a fast lint. The slow lint from
        the *previous* session must never overwrite the cache for the new
        session, even though both lints report version 1. The version check
        alone cannot catch this (1 < 1 is False); the session generation must.
        """
        uri = "file:///reopen-race.sql"

        async def fake_lint(text: str, dialect: str):
            if text == "old-session":
                await asyncio.sleep(0.15)
                return [make_diagnostic(message="old-session-issue")]
            await asyncio.sleep(0.02)
            return [make_diagnostic(message="new-session-issue")]

        with patch.object(linter_service, "lint", side_effect=fake_lint):
            old_open = asyncio.create_task(
                service.handle_did_open(uri, "old-session")
            )
            # Ensure the first session's lint has started.
            await asyncio.sleep(0.02)

            # Close and immediately reopen a new session. Version resets to 1,
            # which is exactly the scenario that defeats a version-only guard.
            await service.handle_did_close(uri)
            new_open = asyncio.create_task(
                service.handle_did_open(uri, "new-session")
            )

            result_old = await old_open
            result_new = await new_open

        # The new session's result is the authoritative one.
        assert result_new["version"] == 1
        assert result_new["diagnostics"][0]["message"] == "new-session-issue"

        # The old session's response must not carry its stale diagnostics.
        assert all(
            d["message"] != "old-session-issue"
            for d in result_old["diagnostics"]
        )

        # The cache for the URI contains only the new session's result; the
        # stale lint never wrote an entry.
        latest, _ = service._cache.get_latest_with_comparison(uri, "ansi")
        assert latest is not None
        assert latest["version"] == 1
        assert latest["diagnostics"][0].message == "new-session-issue"
        assert service._current_generation(uri) == 3

    @pytest.mark.asyncio
    async def test_result_contains_comparison_and_history(self, service):
        """The result payload exposes comparison, timestamp and history."""
        with patch.object(linter_service, "lint",
                          side_effect=lambda text, dialect: [make_diagnostic(message=f"err-{text}")]):
            r1 = await service.handle_did_open("file:///t.sql", "v1")
            r2 = await service.handle_did_change("file:///t.sql", "v2")

        for result in (r1, r2):
            assert "timestamp" in result and result["timestamp"]
            assert "contentHash" in result
            assert "comparison" in result
            assert set(result["comparison"].keys()) == {"added", "removed", "persisting"}
            assert "history" in result

        # The first issue is gone and the second is newly added in r2.
        assert [d["message"] for d in r2["comparison"]["removed"]] == ["err-v1"]
        assert [d["message"] for d in r2["comparison"]["added"]] == ["err-v2"]

        # History lists both versions newest-first.
        assert [h["version"] for h in r2["history"]] == [2, 1]
        assert all("timestamp" in h and "count" in h for h in r2["history"])
