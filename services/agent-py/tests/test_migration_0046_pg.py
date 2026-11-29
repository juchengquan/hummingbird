"""Migration 0046 (Q63) on a real Postgres: an interactive resume that
applied its answers holds the question; one that never did frees it.

Each test seeds rows inside a transaction and rolls everything back. The
tests that applied 0046 by hand to rows written before it went with 0052
(wave 15): 0046's file names the tables 0052 renamed.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import asyncpg
import pytest
import pytest_asyncio

from agent_py import store

from .task_world import DB_URL, pg_only, seed_user

pytestmark = [pg_only, pytest.mark.asyncio]

INTERRUPT = {"type": "interrupt", "interrupts": [{"id": "q", "reason": "approval"}]}


@dataclass
class Db:
    conn: asyncpg.Connection
    user: str
    thread: str

    async def run(
        self,
        status: str,
        *,
        previous: str | None = None,
        mode: str = "interactive",
        applied: bool = False,
        events: tuple[str, ...] = (),
    ) -> str:
        run_id = uuid.uuid4()
        await self.conn.execute(
            "INSERT INTO public.runs (id, user_id, mode, thread_id, conversation_id, goal, "
            "status, outcome, previous_run_id, answers_applied_at, finished_at) "
            "VALUES ($1, $2, $3, $4, $5, 'g', $6, $7::jsonb, $8, "
            "CASE WHEN $9 THEN now() - interval '1 hour' END, "
            "CASE WHEN $6 IN ('running', 'queued') THEN NULL ELSE now() END)",
            run_id,
            uuid.UUID(self.user),
            mode,
            uuid.UUID(self.thread),
            uuid.UUID(self.thread) if mode == "background" else None,
            status,
            json.dumps(INTERRUPT) if status == "paused" else None,
            uuid.UUID(previous) if previous else None,
            applied,
        )
        for seq, kind in enumerate(events, start=1):
            await self.conn.execute(
                "INSERT INTO public.run_events (run_id, user_id, seq, step, kind, payload) "
                "VALUES ($1, $2, $3, 1, $4, '{}'::jsonb)",
                run_id,
                uuid.UUID(self.user),
                seq,
                kind,
            )
        return str(run_id)

    async def applied_at(self, run_id: str) -> Any:
        return await self.conn.fetchval(
            "SELECT answers_applied_at FROM public.runs WHERE id = $1", uuid.UUID(run_id)
        )

    async def status(self, run_id: str) -> str:
        return str(
            await self.conn.fetchval(
                "SELECT status FROM public.runs WHERE id = $1", uuid.UUID(run_id)
            )
        )

    async def resume(self, previous: str) -> tuple[str | None, str | None]:
        """`create_run` of an interactive resume as the user, undone:
        (SQLSTATE, constraint), (None, None) when accepted."""
        attempt = self.conn.transaction()
        await attempt.start()
        try:
            await store._set_user_context(self.conn, user_id=self.user)
            await self.conn.execute(
                "SELECT * FROM public.create_run($1, $2, 'interactive', NULL, $3)",
                uuid.uuid4(),
                uuid.UUID(self.thread),
                uuid.UUID(previous),
            )
        except asyncpg.PostgresError as exc:
            return str(exc.sqlstate), getattr(exc, "constraint_name", None)
        finally:
            await attempt.rollback()
        return None, None


@pytest_asyncio.fixture
async def db() -> AsyncIterator[Db]:
    conn = await asyncpg.connect(DB_URL)
    tx = conn.transaction()
    await tx.start()
    try:
        user, _workspace, thread = await seed_user(conn)
        yield Db(conn, user, thread)
    finally:
        await tx.rollback()
        await conn.close()


APPLIED = ("23505", "runs_answer_applied")
LIVE = ("23505", "runs_one_live_resume")


async def test_an_applied_resume_refuses_by_its_status(db: Db) -> None:
    for status, expected in [
        ("failed", APPLIED),
        ("cancelled", APPLIED),
        ("running", LIVE),
        ("done", LIVE),
    ]:
        paused = await db.run("paused")
        await db.run(status, previous=paused, applied=True)
        assert await db.resume(paused) == expected, status


async def test_a_resume_that_never_applied_frees_the_question(db: Db) -> None:
    paused = await db.run("paused")
    await db.run("failed", previous=paused)
    await db.run("cancelled", previous=paused)
    assert await db.resume(paused) == (None, None)


async def test_deleting_an_applied_resume_ends_the_paused_run(db: Db) -> None:
    paused = await db.run("paused")
    resume = await db.run("failed", previous=paused, applied=True)
    unapplied_paused = await db.run("paused")
    unapplied = await db.run("failed", previous=unapplied_paused)
    await db.conn.execute(
        "DELETE FROM public.runs WHERE id = ANY($1::uuid[])",
        [uuid.UUID(resume), uuid.UUID(unapplied)],
    )
    assert await db.status(paused) == "failed"
    assert await db.resume(paused) == ("55000", None)
    assert await db.status(unapplied_paused) == "paused"
    assert await db.resume(unapplied_paused) == (None, None)
