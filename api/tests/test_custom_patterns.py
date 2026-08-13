import asyncio
import uuid

from api import custom_patterns
from api.custom_patterns import InvalidCustomPattern
from api.tests.test_jobs import requires_db


def _unique_name() -> str:
    # custom_patterns.name has a UNIQUE constraint - each test needs its own
    # name so parallel/repeated runs never collide.
    return f"TEST_PATTERN_{uuid.uuid4().hex[:12].upper()}"


def _run(coro):
    return asyncio.run(coro)


# Every test below wraps its whole body in a single `asyncio.run(...)` call
# (via `_run`), even where that means an inner `async def` doing several
# awaits - not one `asyncio.run()` per DB call. api/db.py's connection pool
# is keyed per event loop, and `asyncio.run()` creates a fresh loop (and so
# a fresh pool, min_size=1) every time it's called; a test file with many
# small `asyncio.run()` calls each opens its own lingering connection that
# doesn't get released particularly promptly, and this file's tests already
# each need several DB round-trips. Real, reproduced problem: an earlier
# version doing that pushed the real Postgres container in
# deploy/docker-compose.dev.yml over its max_connections (100) once combined
# with the rest of the suite - `asyncpg.exceptions.TooManyConnectionsError`,
# not a hypothetical concern.
#
# Every test that creates a pattern also deletes it in a `finally` block -
# an earlier version of several of these didn't, and left real rows behind
# in whatever Postgres the tests ran against every single run (caught
# because the live dev database, not a disposable test one, ended up with
# 30+ leftover "TEST_PATTERN_..." rows after a few suite runs).


@requires_db
def test_create_and_list_pattern():
    async def _test():
        name = _unique_name()
        created = await custom_patterns.create_pattern(name.lower(), r"EMP-\d{6}", "confidential")
        try:
            assert created["name"] == name  # lowercase input is normalized to upper snake case
            assert created["pattern"] == r"EMP-\d{6}"
            assert created["tier"] == "confidential"
            assert created["enabled"] is True

            rows = await custom_patterns.list_patterns()
            assert any(r["id"] == created["id"] for r in rows)
        finally:
            await custom_patterns.delete_pattern(created["id"])

    _run(_test())


@requires_db
def test_create_pattern_rejects_invalid_name():
    async def _test():
        try:
            await custom_patterns.create_pattern("not a valid name!", r"\d+", "internal")
            assert False, "expected InvalidCustomPattern"
        except InvalidCustomPattern as exc:
            assert "uppercase letters" in str(exc)

    _run(_test())


@requires_db
def test_create_pattern_rejects_reserved_name():
    async def _test():
        try:
            await custom_patterns.create_pattern("CNIC", r"\d+", "internal")
            assert False, "expected InvalidCustomPattern"
        except InvalidCustomPattern as exc:
            assert "built-in detector" in str(exc)

    _run(_test())


@requires_db
def test_create_pattern_rejects_invalid_tier():
    async def _test():
        try:
            await custom_patterns.create_pattern(_unique_name(), r"\d+", "top-secret")
            assert False, "expected InvalidCustomPattern"
        except InvalidCustomPattern as exc:
            assert "sensitivity tier" in str(exc)

    _run(_test())


@requires_db
def test_create_pattern_rejects_unsafe_regex():
    async def _test():
        try:
            await custom_patterns.create_pattern(_unique_name(), r"(?=foo)bar", "internal")
            assert False, "expected InvalidCustomPattern"
        except InvalidCustomPattern as exc:
            assert "lookahead" in str(exc)

    _run(_test())


@requires_db
def test_create_pattern_rejects_duplicate_name():
    async def _test():
        name = _unique_name()
        first = await custom_patterns.create_pattern(name, r"\d+", "internal")
        try:
            try:
                await custom_patterns.create_pattern(name, r"\d{2}", "internal")
                assert False, "expected InvalidCustomPattern"
            except InvalidCustomPattern as exc:
                assert "already exists" in str(exc)
        finally:
            await custom_patterns.delete_pattern(first["id"])

    _run(_test())


@requires_db
def test_set_enabled_toggles_and_filters_active_list():
    async def _test():
        name = _unique_name()
        created = await custom_patterns.create_pattern(name, r"\d{4}", "internal")
        try:
            active_names = {d.name for d in (await custom_patterns.load_active_patterns())[0]}
            assert name in active_names

            await custom_patterns.update_pattern(created["id"], enabled=False)
            active_names_after = {d.name for d in (await custom_patterns.load_active_patterns())[0]}
            assert name not in active_names_after

            # still present in the full list, just not the "active" one
            all_names = {r["name"] for r in await custom_patterns.list_patterns()}
            assert name in all_names
        finally:
            await custom_patterns.delete_pattern(created["id"])

    _run(_test())


@requires_db
def test_load_active_patterns_returns_tier_map():
    async def _test():
        from engine.policy import Tier

        name = _unique_name()
        created = await custom_patterns.create_pattern(name, r"\d{4}", "restricted")
        try:
            defs, tiers = await custom_patterns.load_active_patterns()
            assert any(d.name == name for d in defs)
            assert tiers[name] == Tier.RESTRICTED
        finally:
            await custom_patterns.delete_pattern(created["id"])

    _run(_test())


@requires_db
def test_delete_pattern():
    async def _test():
        name = _unique_name()
        created = await custom_patterns.create_pattern(name, r"\d{4}", "internal")
        assert await custom_patterns.delete_pattern(created["id"]) is True
        assert await custom_patterns.delete_pattern(created["id"]) is False

        all_names = {r["name"] for r in await custom_patterns.list_patterns()}
        assert name not in all_names

    _run(_test())


@requires_db
def test_update_pattern_returns_none_for_unknown_id():
    assert _run(custom_patterns.update_pattern(str(uuid.uuid4()), enabled=True)) is None


@requires_db
def test_update_pattern_can_rename_and_change_tier_and_regex():
    async def _test():
        old_name = _unique_name()
        new_name = _unique_name()
        created = await custom_patterns.create_pattern(old_name, r"\d{4}", "internal")
        try:
            updated = await custom_patterns.update_pattern(
                created["id"], name=new_name, pattern=r"\d{6}", tier="restricted"
            )
            assert updated["name"] == new_name
            assert updated["pattern"] == r"\d{6}"
            assert updated["tier"] == "restricted"
            assert updated["enabled"] is True  # untouched field keeps its value

            all_names = {r["name"] for r in await custom_patterns.list_patterns()}
            assert old_name not in all_names
            assert new_name in all_names
        finally:
            await custom_patterns.delete_pattern(created["id"])

    _run(_test())


@requires_db
def test_update_pattern_rejects_unsafe_regex():
    async def _test():
        name = _unique_name()
        created = await custom_patterns.create_pattern(name, r"\d{4}", "internal")
        try:
            try:
                await custom_patterns.update_pattern(created["id"], pattern=r"(?=foo)bar")
                assert False, "expected InvalidCustomPattern"
            except InvalidCustomPattern as exc:
                assert "lookahead" in str(exc)
            # the original pattern must be untouched after a rejected update
            unchanged = next(r for r in await custom_patterns.list_patterns() if r["id"] == created["id"])
            assert unchanged["pattern"] == r"\d{4}"
        finally:
            await custom_patterns.delete_pattern(created["id"])

    _run(_test())
