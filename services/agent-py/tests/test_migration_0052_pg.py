"""Migration 0052 (wave 15, Q159-Q163): runs are called runs.

Reads the catalog of a database with every migration applied (`bun run
test:db`) and fails on any old name left behind: a relation, constraint,
index, policy, trigger or function named after `tasks` / `task_events` /
`task_jobs`, an old column, or a function whose code still names one.
Renaming a table doesn't rewrite a function's code, so a function missed
by 0052 would only fail when it next ran; this finds it now. Also pins
the two removals (Q160). The upgrade of a populated 0051 database is
`test_migration_0052_upgrade_pg.py`.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator

import asyncpg
import pytest
import pytest_asyncio

from .task_world import DB_URL, pg_only

pytestmark = [pg_only, pytest.mark.asyncio]

OLD_TABLES = ("tasks", "task_events", "task_jobs")
OLD_NAME = re.compile(r"^(tasks|task_events|task_jobs)(_|:|$)| (task_jobs|tasks)$")
"""A catalog name derived from an old table: `tasks_pkey`, `task_jobs_ready_idx`,
the policy `tasks: select own`, `users select own task_jobs`."""
OLD_FUNCTIONS = {"enqueue_task_job", "fence_task_job"}
OLD_IN_CODE = re.compile(r"\b(tasks|task_events|task_jobs|parent_task_id|task_id)\b")
"""In a function's code (strings and comments stripped). `task_id` is the old
column of `run_events` / `run_jobs`; parameters are `p_task_id`, which this
doesn't match."""
OLD_IN_LITERAL = re.compile(r"\btasks_(one_live_resume|answer_applied)\b")
"""The two constraint names agent-py maps to 409s, raised as literals."""
KEPT_COLUMNS = {("project_tasks", "task_id"), ("task_schedules", "last_run_task_id")}
"""A board card and a schedule link a task, not a run (Q161)."""


@pytest_asyncio.fixture
async def conn() -> AsyncIterator[asyncpg.Connection]:
    c = await asyncpg.connect(DB_URL)
    try:
        yield c
    finally:
        await c.close()


def code_only(source: str) -> tuple[str, str]:
    """(code, literals) of a function body: `--` and `/* */` comments
    dropped, `'…'` strings (with `''` escapes) set aside."""
    code: list[str] = []
    literals: list[str] = []
    i = 0
    while i < len(source):
        if source[i] == "'":
            j = i + 1
            while True:
                k = source.index("'", j)
                if source[k + 1 : k + 2] == "'":
                    j = k + 2
                    continue
                break
            literals.append(source[i : k + 1])
            code.append(" ")
            i = k + 1
        elif source.startswith("--", i):
            end = source.find("\n", i)
            i = len(source) if end < 0 else end
        elif source.startswith("/*", i):
            i = source.index("*/", i) + 2
        else:
            code.append(source[i])
            i += 1
    return "".join(code), "\n".join(literals)


def test_code_only_sets_strings_and_comments_aside() -> None:
    code, literals = code_only(
        "select 1 from tasks -- tasks\n/* task_jobs */ where x = 'it''s tasks_answer_applied'"
    )
    assert "tasks" in code and "task_jobs" not in code and "it''s" not in code
    assert "tasks_answer_applied" in literals


async def test_the_run_tables_have_their_new_names(conn: asyncpg.Connection) -> None:
    tables = {
        r["relname"]
        for r in await conn.fetch(
            "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace"
            " AND relkind = 'r'"
        )
    }
    assert {"runs", "run_events", "run_jobs", "task_schedules", "project_tasks"} <= tables
    assert tables.isdisjoint(OLD_TABLES)
    columns = {
        (r["table_name"], r["column_name"])
        for r in await conn.fetch(
            "SELECT table_name, column_name FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name IN ('runs', 'run_events', 'run_jobs')"
        )
    }
    assert {("runs", "parent_run_id"), ("run_events", "run_id"), ("run_jobs", "run_id")} <= columns


async def test_no_object_is_named_after_an_old_table(conn: asyncpg.Connection) -> None:
    names = await conn.fetch(
        """
        SELECT 'relation' AS kind, c.relname AS name FROM pg_class c
         WHERE c.relnamespace IN ('public'::regnamespace, 'private'::regnamespace)
        UNION ALL
        SELECT 'constraint', conname FROM pg_constraint
         WHERE connamespace IN ('public'::regnamespace, 'private'::regnamespace)
        UNION ALL
        SELECT 'policy', policyname FROM pg_policies WHERE schemaname = 'public'
        UNION ALL
        SELECT 'trigger', tgname FROM pg_trigger WHERE NOT tgisinternal
        UNION ALL
        SELECT 'function', p.proname FROM pg_proc p
         WHERE p.pronamespace IN ('public'::regnamespace, 'private'::regnamespace)
        """
    )
    left = sorted(
        f"{r['kind']} {r['name']}"
        for r in names
        if OLD_NAME.search(r["name"]) or r["name"] in OLD_FUNCTIONS
    )
    assert left == []


async def test_no_old_column_is_left(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        "SELECT table_name, column_name FROM information_schema.columns"
        " WHERE table_schema IN ('public', 'private')"
        " AND column_name IN ('task_id', 'parent_task_id', 'last_run_task_id')"
    )
    left = {(r["table_name"], r["column_name"]) for r in rows} - KEPT_COLUMNS
    assert left == set()


async def test_no_function_code_names_an_old_table(conn: asyncpg.Connection) -> None:
    rows = await conn.fetch(
        "SELECT p.oid::regprocedure::text AS sig, p.prosrc FROM pg_proc p"
        " WHERE p.pronamespace IN ('public'::regnamespace, 'private'::regnamespace)"
        " AND p.prolang IN (SELECT oid FROM pg_language WHERE lanname IN ('sql', 'plpgsql'))"
    )
    assert rows, "no functions read"
    left = []
    for r in rows:
        code, literals = code_only(r["prosrc"])
        hits = set(OLD_IN_CODE.findall(code)) | set(OLD_IN_LITERAL.findall(literals))
        if hits:
            left.append(f"{r['sig']}: {sorted(hits)}")
    assert left == []


async def test_chat_backend_and_the_realtime_entry_are_gone(conn: asyncpg.Connection) -> None:
    assert not await conn.fetchval(
        "SELECT count(*) FROM information_schema.columns"
        " WHERE table_schema = 'public' AND table_name = 'profiles'"
        " AND column_name = 'chat_backend'"
    )
    published = {
        r["tablename"]
        for r in await conn.fetch(
            "SELECT tablename FROM pg_publication_tables WHERE pubname = 'supabase_realtime'"
        )
    }
    assert published.isdisjoint({"task_events", "run_events"})
