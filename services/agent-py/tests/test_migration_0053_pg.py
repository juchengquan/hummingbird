"""Migration 0053 (right rail wave 2) on a real Postgres (`bun run test:db`).

* `notes.kind`: `'note'` by default (every row a browser from before 0053
  writes), `'explained'` accepted, anything else refused by the check.
* `conversations.saved_item_ids` / `selected_saved_item_ids`: empty by
  default; the owner writes them through RLS like the other `selected_*`
  arrays (0005 / 0006); another user can neither read nor change them.

Every test rolls back its transaction.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from agent_py import store

from .task_world import pg_only, seed_user
from .test_migration_0047_pg import Db, open_db

pytestmark = [pg_only, pytest.mark.asyncio]


@pytest_asyncio.fixture
async def db() -> AsyncIterator[Db]:
    async with open_db() as opened:
        yield opened


async def _as(db: Db, user: str, sql: str, *args: Any) -> tuple[str | None, Any]:
    """(SQLSTATE, None) or (None, value) of `sql` run as `user`, undone."""
    attempt = db.conn.transaction()
    await attempt.start()
    try:
        await store._set_user_context(db.conn, user_id=user)
        value = await db.conn.fetchval(sql, *args)
    except asyncpg.PostgresError as exc:
        return str(exc.sqlstate), None
    finally:
        await attempt.rollback()
    return None, value


async def test_a_note_written_without_a_kind_is_a_note(db: Db) -> None:
    # The insert an older browser sends: no `kind`.
    note = uuid.uuid4()
    refused, kind = await _as(
        db,
        db.user,
        "INSERT INTO public.notes (id, user_id, workspace_id, body) "
        "VALUES ($1, $2, $3, 'b') RETURNING kind",
        note,
        uuid.UUID(db.user),
        uuid.UUID(db.workspace),
    )
    assert refused is None
    assert kind == "note"


async def test_an_explained_note_is_kept_and_any_other_kind_refused(db: Db) -> None:
    insert = (
        "INSERT INTO public.notes (id, user_id, workspace_id, conversation_id, body, kind) "
        "VALUES ($1, $2, $3, $4, 'answer', $5) RETURNING kind"
    )
    args = (uuid.UUID(db.user), uuid.UUID(db.workspace), uuid.UUID(db.thread))
    assert await _as(db, db.user, insert, uuid.uuid4(), *args, "explained") == (None, "explained")
    assert await _as(db, db.user, insert, uuid.uuid4(), *args, "pin") == ("23514", None)
    assert await _as(db, db.user, insert, uuid.uuid4(), *args, None) == ("23502", None)


async def test_the_constraint_is_named_and_the_default_is_note(db: Db) -> None:
    row = await db.conn.fetchrow(
        "SELECT column_default, is_nullable FROM information_schema.columns "
        "WHERE table_schema = 'public' AND table_name = 'notes' AND column_name = 'kind'"
    )
    assert row is not None
    assert row["column_default"] == "'note'::text"
    assert row["is_nullable"] == "NO"
    check = await db.conn.fetchval(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'notes_kind_check'"
    )
    assert "explained" in check and "note" in check


async def test_a_conversation_uses_saved_items_under_its_owners_rls(db: Db) -> None:
    artifact, note = uuid.uuid4(), uuid.uuid4()
    # Empty by default: the seeded conversation never named them.
    empty = await db.conn.fetchrow(
        "SELECT saved_item_ids, selected_saved_item_ids FROM public.conversations WHERE id = $1",
        uuid.UUID(db.thread),
    )
    assert empty is not None
    assert (empty["saved_item_ids"], empty["selected_saved_item_ids"]) == ([], [])

    # The owner's upsert (what the browser's sync sends) keeps both arrays.
    written = await _as(
        db,
        db.user,
        "UPDATE public.conversations SET saved_item_ids = $2, selected_saved_item_ids = $3 "
        "WHERE id = $1 RETURNING cardinality(saved_item_ids) * 10 "
        "+ cardinality(selected_saved_item_ids)",
        uuid.UUID(db.thread),
        [artifact, note],
        [note],
    )
    assert written == (None, 21)

    # Another user sees no row and changes none.
    other, _, _ = await seed_user(db.conn)
    assert await _as(
        db,
        other,
        "SELECT count(*) FROM public.conversations WHERE id = $1",
        uuid.UUID(db.thread),
    ) == (None, 0)
    assert await _as(
        db,
        other,
        "WITH u AS (UPDATE public.conversations SET saved_item_ids = $2 WHERE id = $1 "
        "RETURNING 1) SELECT count(*) FROM u",
        uuid.UUID(db.thread),
        [uuid.uuid4()],
    ) == (None, 0)


async def test_another_users_explained_note_is_not_readable(db: Db) -> None:
    note = uuid.uuid4()
    await db.conn.execute(
        "INSERT INTO public.notes (id, user_id, workspace_id, body, kind) "
        "VALUES ($1, $2, $3, 'mine', 'explained')",
        note,
        uuid.UUID(db.user),
        uuid.UUID(db.workspace),
    )
    other, _, _ = await seed_user(db.conn)
    assert await _as(db, other, "SELECT count(*) FROM public.notes WHERE id = $1", note) == (
        None,
        0,
    )
    assert await _as(db, db.user, "SELECT kind FROM public.notes WHERE id = $1", note) == (
        None,
        "explained",
    )
