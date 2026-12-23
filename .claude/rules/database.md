---
paths:
  - "supabase/**"
  - "scripts/test-db.sh"
  - "scripts/check-migration-versions.ts"
  - "services/agent-py/src/agent_py/{store,jobs,db,barrier,lease,schedules,scheduler}.py"
  - "services/agent-py/src/agent_py/runs/**"
  - "services/agent-py/tests/*_pg.py"
  - "apps/web/lib/shared/supabase/**"
  - "apps/web/lib/client/sync/**"
---

# Database

SQL lives under `supabase/migrations/` as numbered files applied in order (`0001_schema.sql`,
`0002_rls_policies.sql`, `0003_storage.sql`, `0004_conversation_files.sql`,
`0005_mcp.sql`, `0006_url_bookmarks.sql`, `0007_file_full_text.sql`,
`0008_message_compression.sql`, `0009_search_file_sections.sql`,
`0010_message_generated_images.sql`, `0011_prompts.sql`,
`0012_tasks.sql`, `0013_task_checkpoint.sql`,
`0014_task_jobs.sql`, `0015_workspace_canvas.sql`,
`0016_project_mode.sql`, `0017_prompts_workspace.sql`, … `0031_rls_fk_ownership.sql`,
`0032_task_job_lease.sql`, `0033_message_generated_files.sql`,
`0034_task_write_hardening.sql`, `0035_task_schedule_limits.sql`,
`0036_task_job_stale_lease_backfill.sql`,
`0037_validate_artifacts_kind_check.sql`, `0038_mcp_pgcrypto_schema.sql`,
`0039_mcp_upsert_foreign_id.sql`, `0040_task_worker_liveness.sql`,
`0041_runs_on_tasks.sql`, `0042_one_live_resume.sql`,
`0043_answer_once.sql`, `0044_message_turn_persona.sql`,
`0045_background_tasks_correct.sql`, `0046_chat_answer_once.sql`,
`0047_task_identity_and_caps.sql`, `0048_task_read_flags.sql`,
`0049_subagent_exit_entry.sql`, `0050_task_refusal_hints.sql`,
`0051_profile_chat_backend.sql`, `0052_runs_rename.sql`,
`0053_saved_items.sql`) — see `docs/SUPABASE_SETUP.md`
for the hosted-cloud run order, or `docs/SUPABASE_LOCAL.md` for the
local Supabase CLI path (Docker-based, no cloud account needed). For
verifying the file full-text retrieval pipeline end-to-end after
schema or extraction changes, see `docs/SUPABASE_TEST.md`.

**RLS convention (0031).** Every user-data table's permissive `own …`
policy checks the row's own `user_id`; `0031_rls_fk_ownership.sql` adds a
RESTRICTIVE `<table>: fk ownership (insert|update)` policy requiring every
FK to a user-owned table to point at a row with `user_id = auth.uid()`.
A new table (or new FK column) referencing user-owned rows needs the same
restrictive pair, otherwise a user can hang rows off another user's data
via PostgREST.

**Worker tables are not user-writable (0034/0035).** `anon` /
`authenticated` cannot INSERT `runs` or write `run_jobs`; runs are
created with the `create_run` / `create_task_run` RPCs and enqueued with
`enqueue_run_job`. `runs` UPDATE is column-granted to `status` / `finished_at`
/ `updated_at`, and a trigger only allows a live run → `cancelled` /
`failed`. `task_schedules` is column-granted (no `last_run_at` /
`last_run_task_id`), with a trigger enforcing a coarse cron floor and
20 enabled schedules per user; agent-py's schedule routes validate the
exact ≥ 5 min gap. The worker (agent-py, DSN role) is unaffected. A new column a route must write
needs a matching column GRANT.

**The run tables (0041, renamed in 0052).** A run is one row of `runs`
(its log `run_events`, numbered per run; background runs' queue
`run_jobs`), a **task** a background chain: its root run, the resumes
and the sub-agents (`parent_run_id`). Name a new table, column or
function by that rule: row-level → *run*, chain-level → *task*
(`cancel_task`, `mark_task_delivered`, `task_schedules`,
`project_tasks.task_id` keep the word). Cut over with agent-py stopped:
there are no compatibility views. `mode` is
`background` (default — every pre-0041 row and writer) or `interactive`
(runs in agent-py's API process, never queued: a `run_jobs` trigger
refuses them). The thread is `thread_id` (= the conversation id, no FK);
background rows also keep `conversation_id = thread_id`, interactive
rows have `conversation_id` NULL (their conversation may not have synced)
and are deleted with their conversation by a trigger. Interactive runs
are created with the `create_run` RPC (idempotent on the client-minted
id). One live resume per interrupted run (0042): the unique partial
index `runs_one_live_resume` on `previous_run_id` (rows not `failed` /
`cancelled`), surfaced by `create_run` as 23505 with that constraint
name → `409 run_already_resumed`. **Task identity (0047):** every row
has `root_run_id` (its task's first run: a resume's root is its previous
run's, a sub-agent's its parent's; set by the `runs_identity` insert
trigger, no FK), `research`, and — on a root — `result_delivered_at`
(written only through `mark_task_delivered`). A task's current run is
`public.task_run_is_current(t)` / `public.task_current_run_id(t)` (Q75).
At most 5 active top-level tasks per user: `create_run` /
`create_task_run` raise 54000 (`409 limit_reached`), resumes exempt;
schedule fires go through `create_scheduled_task`, which creates the
task already failed at the cap. Each **question** (paused task +
question id) has one winner (0045, Q57/Q58): a runs-API resume refuses a
question a queued / running `respond` job holds (`409
run_already_answered`), `enqueue_run_job` refuses a `respond` to a
question a resume holds or the task doesn't wait on, and a background
resume that set `answers_applied_at` (written before any side effect)
holds it forever. So does an interactive (chat) one (0046, Q63): agent-py
stamps it before its answers take effect, under the user's task lock, and
`create_run` answers a later resume 23505 constraint
`runs_answer_applied` → `409 run_answer_applied` once it has ended (the
paused run stays `interrupted`, Q64). **Background invariants (0045):** terminal is final (a
trigger); cancel = `cancel_task` = the whole task, a child is only
skipped (Q60); the sub-agent barrier is the `runs_ended` /
`runs_deleted` triggers, never a worker's decrement; every multi-row
writer locks in one order — conversation key share →
`private.lock_user_tasks` → task rows → job row. Migrate before deploying
agent-py, with no older agent-py running. **A task list only sees `mode = 'background'`** — a new
reader of `runs` for tasks must filter on it too.
