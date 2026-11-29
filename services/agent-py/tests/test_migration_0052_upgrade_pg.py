"""Migration 0052 on a populated database (wave 15, Q163).

`bun run test:db:upgrade` stops the throwaway database at 0051 and lists
the rest in `AGENT_PY_TEST_DB_PENDING`. This test seeds what 0051's
writers left — a chat run, a queued task with its start job and an
event, a paused task with a sub-agent and events — through 0051's own
functions and names, applies the pending migrations, then reads every
row back through agent-py: the worker's claim, the runs API, a cancel.
Under plain `bun run test:db` (every migration applied) it is skipped.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

import asyncpg
import pytest

from agent_py import jobs, store

from .task_world import DB_URL, MODEL, World, open_world, pg_only, seed_user

PENDING = [Path(p) for p in os.environ.get("AGENT_PY_TEST_DB_PENDING", "").split()]

pytestmark = [
    pg_only,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not any(p.name.startswith("0052_") for p in PENDING),
        reason="needs a database stopped at 0051 (bun run test:db:upgrade)",
    ),
]

INTERRUPT = {"type": "interrupt", "interrupts": [{"id": "q", "reason": "approval"}]}


def _checkpoint(workspace: str) -> str:
    return json.dumps(
        {
            "messages": [{"role": "user", "content": "Do it"}],
            "step": 0,
            "seq": 1,
            "config": {"model": MODEL, "workspaceId": workspace},
        }
    )


async def _seed_at_0051(conn: asyncpg.Connection) -> dict[str, Any]:
    """Rows as 0051's writers make them, in 0051's names."""
    user, workspace, thread = await seed_user(conn)
    uid, tid = uuid.UUID(user), uuid.UUID(thread)
    chat, queued, paused, child = (uuid.uuid4() for _ in range(4))

    async with conn.transaction():
        await store._set_user_context(conn, user_id=user)
        # A chat turn: an interactive run, then finished by agent-py.
        await conn.fetch(
            "SELECT * FROM public.create_run($1, $2, 'interactive', NULL, NULL, 25, NULL)",
            chat,
            tid,
        )
        # A task waiting for the worker: run, first event, start job.
        await conn.execute(
            "SELECT public.create_task_run($1, $2, 'goal', 12, $3::jsonb)",
            queued,
            tid,
            _checkpoint(workspace),
        )
        await conn.execute(
            "INSERT INTO public.task_events (task_id, user_id, seq, step, kind, payload) "
            "VALUES ($1, $2, 1, 0, 'status', '{\"status\": \"queued\"}')",
            queued,
            uid,
        )
        job = await conn.fetchval("SELECT public.enqueue_task_job($1, 'start')", queued)

    await conn.execute(
        "UPDATE public.tasks SET status = 'done', finished_at = now() WHERE id = $1", chat
    )
    # A task paused on a question, with a sub-agent still queued (the DSN
    # role's writes, as the executor makes them).
    await conn.execute(
        "INSERT INTO public.tasks (id, user_id, mode, thread_id, conversation_id, goal, status, "
        "checkpoint, outcome) VALUES ($1, $2, 'background', $3, $3, 'g', 'paused', $4::jsonb, "
        "$5::jsonb)",
        paused,
        uid,
        tid,
        _checkpoint(workspace),
        json.dumps(INTERRUPT),
    )
    await conn.execute(
        "INSERT INTO public.tasks (id, user_id, mode, thread_id, conversation_id, goal, status, "
        "checkpoint, parent_task_id) VALUES ($1, $2, 'background', $3, $3, 'sub', 'queued', "
        "$4::jsonb, $5)",
        child,
        uid,
        tid,
        _checkpoint(workspace),
        paused,
    )
    for seq, status in ((1, "queued"), (2, "running"), (3, "paused")):
        await conn.execute(
            "INSERT INTO public.task_events (task_id, user_id, seq, step, kind, payload) "
            "VALUES ($1, $2, $3, 0, 'status', $4::jsonb)",
            paused,
            uid,
            seq,
            json.dumps({"status": status}),
        )
    return {
        "user": user,
        "thread": thread,
        "chat": str(chat),
        "queued": str(queued),
        "paused": str(paused),
        "child": str(child),
        "job": str(job),
    }


async def _migrate(conn: asyncpg.Connection) -> None:
    for path in PENDING:
        await conn.execute(path.read_text())


async def test_a_populated_0051_database_reads_back_through_agent_py(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = await asyncpg.connect(DB_URL)
    try:
        seeded = await _seed_at_0051(conn)
        await _migrate(conn)
        runs = {
            str(r["id"]): dict(r)
            for r in await conn.fetch(
                "SELECT id, mode, status, parent_run_id, root_run_id FROM public.runs "
                "WHERE user_id = $1",
                uuid.UUID(seeded["user"]),
            )
        }
        events = await conn.fetch(
            "SELECT run_id, seq FROM public.run_events WHERE user_id = $1 ORDER BY run_id, seq",
            uuid.UUID(seeded["user"]),
        )
        job_rows = await conn.fetch(
            "SELECT id, run_id, status FROM public.run_jobs WHERE user_id = $1",
            uuid.UUID(seeded["user"]),
        )
    finally:
        await conn.close()

    # Every row carried over, under the new names.
    assert set(runs) == {seeded[k] for k in ("chat", "queued", "paused", "child")}
    assert runs[seeded["chat"]]["mode"] == "interactive"
    child = runs[seeded["child"]]
    assert str(child["parent_run_id"]) == seeded["paused"]
    assert str(child["root_run_id"]) == seeded["paused"]
    assert sorted((str(e["run_id"]), e["seq"]) for e in events) == sorted(
        [(seeded["queued"], 1)] + [(seeded["paused"], s) for s in (1, 2, 3)]
    )
    assert [(str(j["id"]), str(j["run_id"]), j["status"]) for j in job_rows] == [
        (seeded["job"], seeded["queued"], "queued")
    ]

    # The worker claims the queued job from `run_jobs`.
    pool = await asyncpg.create_pool(DB_URL, min_size=1, max_size=2)
    try:
        claimed = await jobs.claim_next_job(pool)
        assert claimed is not None
        assert (claimed.id, claimed.task_id) == (seeded["job"], seeded["queued"])
        assert await jobs.release_job_to_queue(pool, claimed.id)
    finally:
        await pool.close()

    # The runs API reads and writes them.
    async with open_world(monkeypatch) as world:
        await _read_back(world, seeded)


async def _read_back(world: World, seeded: dict[str, Any]) -> None:
    headers = world.headers(seeded["user"])
    get = lambda path: world.http.get(path, headers=headers)  # noqa: E731

    chat = (await get(f"/v1/runs/{seeded['chat']}")).json()
    assert chat["status"] == "succeeded"

    paused = (await get(f"/v1/runs/{seeded['paused']}")).json()
    assert paused["status"] == "interrupted"
    assert [i["id"] for i in paused["openInterrupts"]] == ["q"]

    child = (await get(f"/v1/runs/{seeded['child']}")).json()
    assert child["parentRunId"] == seeded["paused"]

    listed = (await get(f"/v1/runs?threadId={seeded['thread']}")).json()
    ids = {r["id"] for r in listed["runs"]}
    assert {seeded["queued"], seeded["paused"]} <= ids

    cancelled = await world.http.post(f"/v1/runs/{seeded['queued']}/cancel", headers=headers)
    assert cancelled.status_code == 200, cancelled.text
    assert (await get(f"/v1/runs/{seeded['queued']}")).json()["status"] == "cancelled"
