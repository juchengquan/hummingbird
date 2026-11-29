-- Runs are called runs (wave 15 of docs/PLAN-frontend-backend-split.md,
-- Q159–Q163; the renames Q27 left for Phase 5).
--
-- A run is one row, interactive (a chat turn) or background; a task is a
-- background chain: its root run, the resumes and the sub-agents. 0041 put
-- runs on the task tables; this renames them for what they hold:
--
--   tasks                  → runs
--   task_events            → run_events      (task_id → run_id)
--   task_jobs              → run_jobs        (task_id → run_id)
--   tasks.parent_task_id   → runs.parent_run_id (the runs API's parentRunId)
--
-- Every index, constraint, policy, trigger and trigger function named after
-- an old table follows, `tasks_one_live_resume` and the raised
-- `tasks_answer_applied` included (agent-py maps both to 409s; the wire
-- codes don't change). Row-level functions take the run name
-- (`enqueue_run_job`, `private.fence_run_job`); the ones about a whole task
-- keep theirs (`cancel_task`, `mark_task_delivered`, `create_task_run`,
-- `task_current_run_id`, `task_run_is_current`, `private.lock_user_tasks`,
-- `create_scheduled_task`, …). `task_schedules` keeps its name (it
-- schedules tasks), as do `project_tasks.task_id` (a board card links a
-- task) and `task_schedules.last_run_task_id`.
--
-- No columns move: the background-only ones (`goal`, `step`, `max_steps`,
-- `checkpoint`, the child counts, `answered_question_ids`, `research`) stay
-- columns, kept per mode by `runs_run_shape_check` (Q159).
--
-- Renaming a table doesn't touch a function's code (only parsed objects —
-- policies, checks, defaults, triggers, FKs — follow by oid), so every
-- function that names an old table or column is replaced below with the
-- same body under the new names. Renamed functions are renamed first, so
-- their grants and settings carry over.
--
-- Also dropped (Q160): `profiles.chat_backend` (unread since wave 13) and
-- `task_events` from the `supabase_realtime` publication (no subscriber:
-- the tasks panel reads `/v1/runs`).
--
-- Cutover (Q162): stop agent-py, apply this, start an agent-py built from
-- the same commit. There are no compatibility views: nothing but agent-py
-- reads these tables. Rows carry over untouched.

-- ── Unused ─────────────────────────────────────────────────────────────

do $$
begin
  if exists (select 1 from pg_publication_tables
              where pubname = 'supabase_realtime'
                and schemaname = 'public' and tablename = 'task_events') then
    alter publication supabase_realtime drop table public.task_events;
  end if;
end
$$;

alter table public.profiles drop column if exists chat_backend;

-- ── Tables, columns, sequence ──────────────────────────────────────────

alter table public.tasks rename to runs;
alter table public.task_events rename to run_events;
alter table public.task_jobs rename to run_jobs;

alter table public.runs rename column parent_task_id to parent_run_id;
alter table public.run_events rename column task_id to run_id;
alter table public.run_jobs rename column task_id to run_id;

alter sequence public.task_events_id_seq rename to run_events_id_seq;

-- ── Constraints (an index-backed one renames its index too) ────────────

alter table public.runs rename constraint tasks_pkey to runs_pkey;
alter table public.runs rename constraint tasks_conversation_id_fkey to runs_conversation_id_fkey;
alter table public.runs rename constraint tasks_mode_check to runs_mode_check;
alter table public.runs rename constraint tasks_parent_task_id_fkey to runs_parent_run_id_fkey;
alter table public.runs rename constraint tasks_previous_run_id_fkey to runs_previous_run_id_fkey;
alter table public.runs rename constraint tasks_result_message_id_fkey to runs_result_message_id_fkey;
alter table public.runs rename constraint tasks_run_shape_check to runs_run_shape_check;
alter table public.runs rename constraint tasks_status_check to runs_status_check;
alter table public.runs rename constraint tasks_user_id_fkey to runs_user_id_fkey;

alter table public.run_events rename constraint task_events_pkey to run_events_pkey;
alter table public.run_events rename constraint task_events_task_id_fkey to run_events_run_id_fkey;
alter table public.run_events rename constraint task_events_task_id_seq_key to run_events_run_id_seq_key;
alter table public.run_events rename constraint task_events_user_id_fkey to run_events_user_id_fkey;

alter table public.run_jobs rename constraint task_jobs_pkey to run_jobs_pkey;
alter table public.run_jobs rename constraint task_jobs_status_check to run_jobs_status_check;
alter table public.run_jobs rename constraint task_jobs_task_id_fkey to run_jobs_run_id_fkey;
alter table public.run_jobs rename constraint task_jobs_user_id_fkey to run_jobs_user_id_fkey;

-- ── Indexes ────────────────────────────────────────────────────────────

alter index public.tasks_active_idx rename to runs_active_idx;
alter index public.tasks_interactive_lease_idx rename to runs_interactive_lease_idx;
alter index public.tasks_one_live_resume rename to runs_one_live_resume;
alter index public.tasks_parent_task_id_idx rename to runs_parent_run_id_idx;
alter index public.tasks_previous_run_id_idx rename to runs_previous_run_id_idx;
alter index public.tasks_user_conversation_idx rename to runs_user_conversation_idx;
alter index public.tasks_user_created_idx rename to runs_user_created_idx;
alter index public.tasks_user_root_idx rename to runs_user_root_idx;
alter index public.tasks_user_thread_created_idx rename to runs_user_thread_created_idx;

alter index public.task_events_task_seq_idx rename to run_events_run_seq_idx;

alter index public.task_jobs_lease_idx rename to run_jobs_lease_idx;
alter index public.task_jobs_ready_idx rename to run_jobs_ready_idx;
alter index public.task_jobs_task_id_idx rename to run_jobs_run_id_idx;
alter index public.task_jobs_updated_at_idx rename to run_jobs_updated_at_idx;
alter index public.task_jobs_user_queued_idx rename to run_jobs_user_queued_idx;

-- ── Policies ───────────────────────────────────────────────────────────

alter policy "tasks: delete own" on public.runs rename to "runs: delete own";
alter policy "tasks: fk ownership (insert)" on public.runs rename to "runs: fk ownership (insert)";
alter policy "tasks: fk ownership (update)" on public.runs rename to "runs: fk ownership (update)";
alter policy "tasks: insert own" on public.runs rename to "runs: insert own";
alter policy "tasks: select own" on public.runs rename to "runs: select own";
alter policy "tasks: update own" on public.runs rename to "runs: update own";

alter policy "task_events: fk ownership (insert)" on public.run_events rename to "run_events: fk ownership (insert)";
alter policy "task_events: insert own" on public.run_events rename to "run_events: insert own";
alter policy "task_events: select own" on public.run_events rename to "run_events: select own";

alter policy "task_jobs: fk ownership (insert)" on public.run_jobs rename to "run_jobs: fk ownership (insert)";
alter policy "users insert own task_jobs" on public.run_jobs rename to "users insert own run_jobs";
alter policy "users select own task_jobs" on public.run_jobs rename to "users select own run_jobs";

-- ── Triggers and their functions ───────────────────────────────────────

alter trigger tasks_deleted on public.runs rename to runs_deleted;
alter trigger tasks_ended on public.runs rename to runs_ended;
alter trigger tasks_guard_api_update on public.runs rename to runs_guard_api_update;
alter trigger tasks_identity on public.runs rename to runs_identity;
alter trigger tasks_interactive_resume_deleted on public.runs rename to runs_interactive_resume_deleted;
alter trigger tasks_lock_caller on public.runs rename to runs_lock_caller;
alter trigger tasks_run_shape on public.runs rename to runs_run_shape;
alter trigger tasks_terminal_is_final on public.runs rename to runs_terminal_is_final;
alter trigger task_jobs_background_only on public.run_jobs rename to run_jobs_background_only;

alter function private.tasks_deleted() rename to runs_deleted;
alter function private.tasks_ended() rename to runs_ended;
alter function private.tasks_guard_api_update() rename to runs_guard_api_update;
alter function private.tasks_identity() rename to runs_identity;
alter function private.tasks_interactive_resume_deleted() rename to runs_interactive_resume_deleted;
alter function private.tasks_lock_caller() rename to runs_lock_caller;
alter function private.tasks_run_shape() rename to runs_run_shape;
alter function private.tasks_terminal_is_final() rename to runs_terminal_is_final;
alter function private.task_jobs_background_only() rename to run_jobs_background_only;

-- ── Row-level functions ────────────────────────────────────────────────

alter function public.enqueue_task_job(uuid, text, jsonb, timestamptz) rename to enqueue_run_job;
alter function private.fence_task_job(uuid, integer) rename to fence_run_job;

-- ── Every function that names an old table or column, under the new names
-- (bodies otherwise as 0051 left them) ──────────────────────────────────

-- was private.active_task_count(uuid)
create or replace function private.active_task_count(p_user_id uuid)
 RETURNS integer
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
  select count(*)::integer
    from public.runs t
   where t.user_id = p_user_id
     and t.mode = 'background'
     and t.parent_run_id is null
     and t.status in ('queued', 'running', 'paused')
     and public.task_run_is_current_by(
           t.id, t.user_id, t.previous_run_id, t.status, t.answers_applied_at);
$function$
;

-- was private.cancel_task_tree(uuid)
create or replace function private.cancel_task_tree(p_task_id uuid)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_user uuid;
begin
  select t.user_id into v_user
    from public.runs t
   where t.id = p_task_id and t.mode = 'background';
  if not found then
    return;
  end if;
  with recursive earlier(id, previous_run_id) as (
    select t.id, t.previous_run_id from public.runs t where t.id = p_task_id
    union
    select t.id, t.previous_run_id
      from public.runs t
      join earlier e on t.id = e.previous_run_id
     where t.user_id = v_user and t.mode = 'background'
  ), whole(id) as (
    select e.id from earlier e
    union
    select t.id
      from public.runs t
      join whole w on t.previous_run_id = w.id or t.parent_run_id = w.id
     where t.user_id = v_user and t.mode = 'background'
  )
  update public.runs t
     set status = 'cancelled',
         outcome = '{"type":"cancelled"}'::jsonb,
         finished_at = now(),
         updated_at = now(),
         lease_expires_at = null
   where t.id in (select w.id from whole w)
     and t.status in ('queued', 'running', 'paused');
end;
$function$
;

-- was private.conversations_delete_thread_runs()
create or replace function private.conversations_delete_thread_runs()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
begin
  delete from public.runs t
   where t.thread_id = old.id
     and t.user_id = old.user_id
     and t.conversation_id is null;
  return old;
end;
$function$
;

-- was private.fence_task_job(uuid,integer)
create or replace function private.fence_run_job(p_job_id uuid, p_attempts integer)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
  v_task uuid;
  v_user uuid;
begin
  select j.run_id, j.user_id into v_task, v_user
    from public.run_jobs j
   where j.id = p_job_id;
  if not found then
    return false;
  end if;
  perform private.lock_task_scope(v_user, v_task);
  perform 1 from public.runs t where t.id = v_task for no key update;
  perform 1 from public.run_jobs j
    where j.id = p_job_id and j.attempts = p_attempts and j.status = 'running'
    for share;
  return found;
end;
$function$
;

-- was private.lock_task_scope(uuid,uuid)
create or replace function private.lock_task_scope(p_user_id uuid, p_task_id uuid)
 RETURNS void
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
  v_conversation uuid;
begin
  select t.conversation_id into v_conversation
    from public.runs t
   where t.id = p_task_id and t.user_id = p_user_id;
  if v_conversation is not null then
    perform 1 from public.conversations c where c.id = v_conversation for key share;
  end if;
  perform private.lock_user_tasks(p_user_id);
end;
$function$
;

-- was private.note_subagent_exit(tasks)
create or replace function private.note_subagent_exit(p_child public.runs)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_parent record;
begin
  select t.status, t.step
    into v_parent
    from public.runs t
   where t.id = p_child.parent_run_id and t.user_id = p_child.user_id
     for no key update;
  if not found or v_parent.status <> 'paused' then
    return;
  end if;
  insert into public.run_events (run_id, user_id, seq, step, kind, payload)
  values (
    p_child.parent_run_id,
    p_child.user_id,
    (select coalesce(max(e.seq), 0) + 1
       from public.run_events e
      where e.run_id = p_child.parent_run_id),
    coalesce(v_parent.step, 0),
    'handoff',
    jsonb_build_object(
      'agent', coalesce(nullif(p_child.checkpoint #>> '{subagent,personaSlug}', ''), 'subagent'),
      'phase', 'exit',
      'childTaskId', p_child.id::text
    )
  )
  on conflict (run_id, seq) do nothing;
end;
$function$
;

-- was private.question_held_by_respond(uuid,text)
create or replace function private.question_held_by_respond(p_task_id uuid, p_question text)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
  return exists (
    select 1 from public.run_jobs j
     where j.run_id = p_task_id
       and j.action = 'respond'
       and j.status in ('queued', 'running')
       and j.payload ->> 'requestId' = p_question
  );
end;
$function$
;

-- was private.question_held_by_resume(uuid,text)
create or replace function private.question_held_by_resume(p_task_id uuid, p_question text)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
  return exists (
    select 1
      from public.runs r
      join public.runs p on p.id = r.previous_run_id and p.user_id = r.user_id
     where r.previous_run_id = p_task_id
       and (r.status not in ('failed', 'cancelled')
            or (r.answers_applied_at is not null
                and (r.answered_question_ids is null
                     or p_question = any (r.answered_question_ids))))
  );
end;
$function$
;

-- was private.settle_barrier(uuid,uuid)
create or replace function private.settle_barrier(p_parent_id uuid, p_user_id uuid)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_parent record;
  v_live integer;
begin
  select t.status, t.pending_children,
         coalesce(t.checkpoint ? 'awaiting_children', false) as awaiting
    into v_parent
    from public.runs t
   where t.id = p_parent_id and t.user_id = p_user_id
     for no key update;
  if not found or v_parent.status in ('done', 'failed', 'cancelled') then
    return;
  end if;
  select count(*) into v_live
    from public.runs c
   where c.parent_run_id = p_parent_id
     and c.user_id = p_user_id
     and c.status in ('queued', 'running', 'paused');
  if v_live = v_parent.pending_children then
    return;
  end if;
  update public.runs t
     set pending_children = v_live, updated_at = now()
   where t.id = p_parent_id and t.user_id = p_user_id;
  if v_live = 0
     and v_parent.pending_children > 0
     and v_parent.status = 'paused'
     and v_parent.awaiting then
    insert into public.run_jobs (run_id, user_id, action, payload, status, scheduled_at)
    values (p_parent_id, p_user_id, 'continue', '{}'::jsonb, 'queued', now());
  end if;
end;
$function$
;

-- was private.task_child_count(uuid)
create or replace function private.task_child_count(p_task_id uuid)
 RETURNS integer
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
  select count(*)::integer
    from public.runs t
    join public.runs c
      on c.user_id = t.user_id
     and c.root_run_id = coalesce(t.root_run_id, t.id)
     and c.parent_run_id is not null
   where t.id = p_task_id;
$function$
;

-- was private.task_jobs_background_only()
create or replace function private.run_jobs_background_only()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
begin
  if exists (select 1 from public.runs t
              where t.id = new.run_id and t.mode = 'interactive') then
    raise exception 'interactive runs have no jobs (task %)', new.run_id
      using errcode = '55000';
  end if;
  return new;
end;
$function$
;

-- was private.task_waits_on(uuid,text)
create or replace function private.task_waits_on(p_task_id uuid, p_question text)
 RETURNS boolean
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
declare
  v_task record;
begin
  select t.user_id, t.status, t.outcome,
         t.awaiting_children as awaiting
    into v_task
    from public.runs t
   where t.id = p_task_id;
  if not found or v_task.status <> 'paused' or p_question is null then
    return false;
  end if;
  if v_task.outcome ->> 'type' = 'interrupt' then
    return coalesce(
      v_task.outcome -> 'interrupts'
        @> jsonb_build_array(jsonb_build_object('id', p_question)),
      false
    );
  end if;
  if v_task.awaiting then
    return false;
  end if;
  return coalesce((
    select e.payload ->> 'approvalId' = p_question
      from public.run_events e
     where e.run_id = p_task_id
       and e.user_id = v_task.user_id
       and e.kind = 'approval'
       and e.payload ->> 'phase' = 'request'
       and not exists (
         select 1 from public.run_events a
          where a.run_id = e.run_id
            and a.user_id = e.user_id
            and a.kind = 'approval'
            and a.seq > e.seq
            and a.payload ->> 'phase' = 'response'
            and a.payload ->> 'approvalId' = e.payload ->> 'approvalId')
     order by e.seq desc
     limit 1
  ), false);
end;
$function$
;

-- was private.tasks_deleted()
create or replace function private.runs_deleted()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
begin
  if old.parent_run_id is not null and old.status in ('queued', 'running', 'paused') then
    perform private.settle_barrier(old.parent_run_id, old.user_id);
  end if;
  -- Deleting the resume that applied an answer must not reopen the
  -- question: the approved tool may already have run.
  if old.previous_run_id is not null and old.answers_applied_at is not null then
    update public.runs p
       set status = 'failed',
           outcome = jsonb_build_object(
             'type', 'error',
             'code', 'invalid_state',
             'message', 'An answer to this question was already applied. Run the task again.'
           ),
           finished_at = now(),
           updated_at = now()
     where p.id = old.previous_run_id
       and p.user_id = old.user_id
       and p.mode = 'background'
       and p.status = 'paused'
       and (old.answered_question_ids is null
            or exists (select 1 from unnest(old.answered_question_ids) q(id)
                        where private.task_waits_on(p.id, q.id)));
  end if;
  return null;
end;
$function$
;

-- was private.tasks_ended()
create or replace function private.runs_ended()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
begin
  if new.status = 'cancelled' then
    perform private.cancel_task_tree(new.id);
  else
    update public.runs c
       set status = 'cancelled',
           outcome = '{"type":"cancelled"}'::jsonb,
           finished_at = now(),
           updated_at = now()
     where c.parent_run_id = new.id
       and c.user_id = new.user_id
       and c.status in ('queued', 'running', 'paused');
  end if;
  if new.parent_run_id is not null then
    perform private.note_subagent_exit(new);
    perform private.settle_barrier(new.parent_run_id, new.user_id);
  end if;
  return null;
end;
$function$
;

-- was private.tasks_identity()
create or replace function private.runs_identity()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_root uuid;
  v_research boolean;
begin
  if new.root_run_id is null then
    if new.parent_run_id is not null then
      select coalesce(p.root_run_id, p.id) into v_root
        from public.runs p
       where p.id = new.parent_run_id and p.user_id = new.user_id;
    elsif new.previous_run_id is not null then
      select coalesce(p.root_run_id, p.id), p.research into v_root, v_research
        from public.runs p
       where p.id = new.previous_run_id and p.user_id = new.user_id;
    end if;
    new.root_run_id := coalesce(v_root, new.id);
  end if;
  if not new.research
     and (coalesce(v_research, false)
          or new.checkpoint #>> '{config,mode}' = 'research') then
    new.research := true;
  end if;
  return new;
end;
$function$
;

-- was private.tasks_interactive_resume_deleted()
create or replace function private.runs_interactive_resume_deleted()
 RETURNS trigger
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
begin
  -- The approved tool may already have run: the question must not reopen.
  update public.runs p
     set status = 'failed',
         outcome = jsonb_build_object(
           'type', 'error',
           'code', 'invalid_state',
           'message', 'An answer to this question was already applied. Send the message again.'
         ),
         finished_at = now(),
         updated_at = now()
   where p.id = old.previous_run_id
     and p.user_id = old.user_id
     and p.mode = 'interactive'
     and p.status = 'paused';
  return null;
end;
$function$
;

-- was cancel_task(uuid)
create or replace function public.cancel_task(p_task_id uuid)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_uid uuid := auth.uid();
  v_mode text;
begin
  if v_uid is null then
    raise exception 'not authenticated' using errcode = '42501';
  end if;
  select t.mode into v_mode
    from public.runs t
   where t.id = p_task_id and t.user_id = v_uid;
  if not found then
    raise exception 'task not found' using errcode = 'P0002';
  end if;
  perform private.lock_task_scope(v_uid, p_task_id);
  perform 1 from public.runs t
    where t.id = p_task_id and t.user_id = v_uid
    for no key update;
  if not found then
    raise exception 'task not found' using errcode = 'P0002';
  end if;
  if v_mode = 'background' then
    perform private.cancel_task_tree(p_task_id);
  else
    -- An interactive run is cancelled alone (Q24: stopping a resume
    -- leaves the question of the run before it answerable).
    update public.runs t
       set status = 'cancelled',
           outcome = '{"type":"cancelled"}'::jsonb,
           finished_at = now(),
           updated_at = now(),
           lease_expires_at = null
     where t.id = p_task_id
       and t.user_id = v_uid
       and t.status in ('queued', 'running', 'paused');
  end if;
end;
$function$
;

-- was create_run(uuid,uuid,text,text,uuid,integer,jsonb,integer)
create or replace function public.create_run(p_id uuid, p_thread_id uuid, p_mode text, p_goal text DEFAULT NULL::text, p_previous_run_id uuid DEFAULT NULL::uuid, p_max_steps integer DEFAULT NULL::integer, p_checkpoint jsonb DEFAULT NULL::jsonb, p_lease_seconds integer DEFAULT NULL::integer)
 RETURNS TABLE(id uuid, status text, created boolean)
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_uid uuid := auth.uid();
  v_status text;
  v_inserted uuid;
  v_existing record;
  v_previous record;
  v_questions text[];
  v_question text;
  v_applied text;
  v_thread_owned boolean := false;
  v_constraint text;
begin
  if v_uid is null then
    raise exception 'not authenticated' using errcode = '42501';
  end if;
  if p_id is null or p_thread_id is null then
    raise exception 'run id and thread id are required' using errcode = '22023';
  end if;
  if p_mode is null or p_mode not in ('interactive', 'background') then
    raise exception 'invalid run mode' using errcode = '22023';
  end if;

  if p_mode = 'background' then
    perform 1 from public.conversations c
      where c.id = p_thread_id and c.user_id = v_uid
      for key share;
    v_thread_owned := found;
  end if;
  perform private.lock_user_tasks(v_uid);

  -- An idempotent retry answers before any validation of the new body,
  -- so it cannot fail on state that changed since the first request (the
  -- cap included). Under the lock: a concurrent retry sees the first
  -- request's row.
  select t.user_id, t.thread_id, t.mode, t.status
    into v_existing
    from public.runs t
   where t.id = p_id;
  if found then
    if v_existing.user_id = v_uid
       and v_existing.thread_id = p_thread_id
       and v_existing.mode = p_mode then
      return query select p_id, v_existing.status, false;
      return;
    end if;
    raise exception 'run id conflict' using errcode = '23505';
  end if;

  if p_previous_run_id is not null then
    select t.status, t.mode, t.parent_run_id
      into v_previous
      from public.runs t
     where t.id = p_previous_run_id
       and t.user_id = v_uid
       and t.thread_id = p_thread_id
       for no key update;
    if not found then
      raise exception 'previous run not found' using errcode = 'P0002';
    end if;
    if v_previous.mode <> p_mode then
      raise exception 'previous run has another mode' using errcode = '55000';
    end if;
    if v_previous.parent_run_id is not null then
      raise exception 'previous run is a sub-agent run' using errcode = '55000';
    end if;
    if p_mode = 'background' then
      if jsonb_typeof(p_checkpoint #> '{resume,answers}') = 'array' then
        select array_agg(distinct a ->> 'interruptId')
          into v_questions
          from jsonb_array_elements(p_checkpoint #> '{resume,answers}') a;
      end if;
      if v_questions is null or array_position(v_questions, null) is not null then
        raise exception 'invalid resume answers' using errcode = '22023';
      end if;
      foreach v_question in array v_questions loop
        if private.question_held_by_resume(p_previous_run_id, v_question) then
          -- 0047: one that applied the answer and then ended holds it for
          -- good (Q57) — the same refusal as chat's (0046).
          perform 1
             from public.runs r
            where r.previous_run_id = p_previous_run_id
              and r.user_id = v_uid
              and r.status in ('failed', 'cancelled')
              and r.answers_applied_at is not null
              and (r.answered_question_ids is null
                   or v_question = any (r.answered_question_ids));
          if found then
            raise exception 'answer already applied'
              using errcode = '23505', constraint = 'runs_answer_applied';
          end if;
          raise exception 'run already resumed'
            using errcode = '23505', constraint = 'runs_one_live_resume';
        end if;
        if private.question_held_by_respond(p_previous_run_id, v_question) then
          raise exception 'run already answered' using errcode = '55000';
        end if;
        if not private.task_waits_on(p_previous_run_id, v_question) then
          raise exception 'previous run is not waiting on these answers'
            using errcode = '55000';
        end if;
      end loop;
    elsif v_previous.status <> 'paused' then
      raise exception 'previous run is not waiting on these answers'
        using errcode = '55000';
    else
      -- Q63: a resume that applied the answers holds the questions for
      -- good, whatever its status. The stamp is written under the lock
      -- taken above, so it can't land between this check and the insert;
      -- an ended resume's status can, so any applied resume refuses.
      select r.status
        into v_applied
        from public.runs r
       where r.previous_run_id = p_previous_run_id
         and r.user_id = v_uid
         and r.answers_applied_at is not null
       order by (r.status in ('failed', 'cancelled')) desc
       limit 1;
      if found then
        if v_applied in ('failed', 'cancelled') then
          raise exception 'answer already applied'
            using errcode = '23505', constraint = 'runs_answer_applied';
        end if;
        raise exception 'run already resumed'
          using errcode = '23505', constraint = 'runs_one_live_resume';
      end if;
    end if;
  end if;

  begin
  if p_mode = 'background' then
    if p_max_steps is null or p_max_steps < 1 or p_max_steps > 50 then
      raise exception 'max_steps must be between 1 and 50' using errcode = '22023';
    end if;
    if p_checkpoint is null
       or jsonb_typeof(p_checkpoint) <> 'object'
       or jsonb_typeof(p_checkpoint -> 'messages') is distinct from 'array'
       or jsonb_typeof(p_checkpoint -> 'config') is distinct from 'object' then
      raise exception 'invalid checkpoint' using errcode = '22023';
    end if;
    -- SECURITY DEFINER skips RLS (and 0031's FK-ownership policy), so the
    -- conversation's owner is checked here.
    if not v_thread_owned then
      raise exception 'thread not found' using errcode = 'P0002';
    end if;
    -- Q79: a new task, not an answer, under the user's task lock.
    if p_previous_run_id is null and private.task_cap_reached(v_uid) then
      raise exception 'too many active tasks (at most 5 per user)'
        using errcode = '54000', hint = 'task_cap';
    end if;

    insert into public.runs (
      id, user_id, mode, thread_id, conversation_id, goal, status, step,
      max_steps, started_at, checkpoint, previous_run_id, answered_question_ids
    )
    values (
      p_id, v_uid, 'background', p_thread_id, p_thread_id,
      left(coalesce(p_goal, ''), 2000), 'queued', 0, p_max_steps, now(),
      jsonb_set(
        jsonb_set(jsonb_set(p_checkpoint, '{step}', '0'::jsonb), '{seq}', '1'::jsonb),
        '{config,maxSteps}', to_jsonb(p_max_steps)
      ),
      p_previous_run_id, v_questions
    )
    on conflict on constraint runs_pkey do nothing
    returning runs.id, runs.status into v_inserted, v_status;
  else
    if p_max_steps is not null and (p_max_steps < 1 or p_max_steps > 50) then
      raise exception 'max_steps must be between 1 and 50' using errcode = '22023';
    end if;
    if p_checkpoint is not null and jsonb_typeof(p_checkpoint) <> 'object' then
      raise exception 'invalid checkpoint' using errcode = '22023';
    end if;

    insert into public.runs (
      id, user_id, mode, thread_id, conversation_id, goal, status, step,
      max_steps, started_at, checkpoint, previous_run_id, lease_expires_at
    )
    values (
      p_id, v_uid, 'interactive', p_thread_id, null,
      left(p_goal, 2000), 'running', 0, coalesce(p_max_steps, 25), now(),
      p_checkpoint, p_previous_run_id,
      now() + make_interval(secs => least(greatest(coalesce(p_lease_seconds, 120), 10), 3600))
    )
    on conflict on constraint runs_pkey do nothing
    returning runs.id, runs.status into v_inserted, v_status;
  end if;
  exception when unique_violation then
    -- Only the live-resume index can be violated here (the primary key
    -- is the ON CONFLICT arbiter): another run already answers
    -- p_previous_run_id and is not failed / cancelled.
    get stacked diagnostics v_constraint = constraint_name;
    if v_constraint = 'runs_one_live_resume' then
      raise exception 'run already resumed'
        using errcode = '23505', constraint = 'runs_one_live_resume';
    end if;
    raise;
  end;

  if v_inserted is null then
    -- Lost a race with a create of the same id by another user.
    raise exception 'run id conflict' using errcode = '23505';
  end if;

  return query select v_inserted, v_status, true;
end;
$function$
;

-- was create_scheduled_task(uuid,uuid,uuid,text,integer,jsonb)
create or replace function public.create_scheduled_task(p_id uuid, p_user_id uuid, p_conversation_id uuid, p_goal text, p_max_steps integer, p_checkpoint jsonb)
 RETURNS text
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_checkpoint jsonb;
  v_queued jsonb;
begin
  if p_id is null or p_user_id is null or p_conversation_id is null then
    raise exception 'task id, user id and conversation id are required' using errcode = '22023';
  end if;
  if p_max_steps is null or p_max_steps < 1 or p_max_steps > 50 then
    raise exception 'max_steps must be between 1 and 50' using errcode = '22023';
  end if;
  if p_checkpoint is null
     or jsonb_typeof(p_checkpoint) <> 'object'
     or jsonb_typeof(p_checkpoint -> 'messages') is distinct from 'array'
     or jsonb_typeof(p_checkpoint -> 'config') is distinct from 'object' then
    raise exception 'invalid checkpoint' using errcode = '22023';
  end if;

  perform 1 from public.conversations c
    where c.id = p_conversation_id and c.user_id = p_user_id
    for key share;
  if not found then
    raise exception 'conversation not found' using errcode = 'P0002';
  end if;
  perform private.lock_user_tasks(p_user_id);

  v_checkpoint := jsonb_set(
    jsonb_set(jsonb_set(p_checkpoint, '{step}', '0'::jsonb), '{seq}', '1'::jsonb),
    '{config,maxSteps}', to_jsonb(p_max_steps)
  );
  v_queued := jsonb_build_object('status', 'queued', 'maxSteps', p_max_steps);

  if private.task_cap_reached(p_user_id) then
    insert into public.runs (
      id, user_id, conversation_id, goal, status, step, max_steps,
      started_at, finished_at, checkpoint, outcome
    )
    values (
      p_id, p_user_id, p_conversation_id, left(coalesce(p_goal, ''), 2000),
      'failed', 0, p_max_steps, now(), now(), v_checkpoint,
      jsonb_build_object(
        'type', 'error',
        'code', 'limit_reached',
        'message', 'Skipped: 5 tasks were already active. Finish or cancel one, and the next run of this schedule will start.'
      )
    );
    insert into public.run_events (run_id, user_id, seq, step, kind, payload)
    values
      (p_id, p_user_id, 1, 0, 'status', v_queued),
      (p_id, p_user_id, 2, 0, 'result', jsonb_build_object(
        'status', 'failed',
        'errorCode', 'limit_reached',
        'error', 'Skipped: 5 tasks were already active. Finish or cancel one, and the next run of this schedule will start.'
      ));
    return 'failed';
  end if;

  insert into public.runs (
    id, user_id, conversation_id, goal, status, step, max_steps, started_at, checkpoint
  )
  values (
    p_id, p_user_id, p_conversation_id, left(coalesce(p_goal, ''), 2000),
    'queued', 0, p_max_steps, now(), v_checkpoint
  );
  insert into public.run_events (run_id, user_id, seq, step, kind, payload)
  values (p_id, p_user_id, 1, 0, 'status', v_queued);
  insert into public.run_jobs (run_id, user_id, action, payload, status, scheduled_at)
  values (p_id, p_user_id, 'start', '{}'::jsonb, 'queued', now());
  return 'queued';
end;
$function$
;

-- was create_task_run(uuid,uuid,text,integer,jsonb)
create or replace function public.create_task_run(p_id uuid, p_conversation_id uuid, p_goal text, p_max_steps integer, p_checkpoint jsonb)
 RETURNS void
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_uid uuid := auth.uid();
begin
  if v_uid is null then
    raise exception 'not authenticated' using errcode = '42501';
  end if;

  if p_max_steps is null or p_max_steps < 1 or p_max_steps > 50 then
    raise exception 'max_steps must be between 1 and 50' using errcode = '22023';
  end if;

  if p_checkpoint is null
     or jsonb_typeof(p_checkpoint) <> 'object'
     or jsonb_typeof(p_checkpoint -> 'messages') is distinct from 'array'
     or jsonb_typeof(p_checkpoint -> 'config') is distinct from 'object' then
    raise exception 'invalid checkpoint' using errcode = '22023';
  end if;

  -- SECURITY DEFINER skips RLS (and 0031's FK-ownership policy), so the
  -- conversation's owner is checked here — then 0045's lock order.
  perform 1 from public.conversations c
    where c.id = p_conversation_id and c.user_id = v_uid
    for key share;
  if not found then
    raise exception 'conversation not found' using errcode = 'P0002';
  end if;
  perform private.lock_user_tasks(v_uid);

  if private.task_cap_reached(v_uid) then
    raise exception 'too many active tasks (at most 5 per user)'
      using errcode = '54000', hint = 'task_cap';
  end if;

  insert into public.runs (
    id, user_id, conversation_id, goal, status, step, max_steps,
    started_at, checkpoint
  )
  values (
    p_id, v_uid, p_conversation_id, left(coalesce(p_goal, ''), 2000),
    'queued', 0, p_max_steps, now(),
    -- A fresh run starts at step 0 / seq 1 (the route's synthetic
    -- `status:queued` event); the step budget the worker reads is the
    -- validated column value, not whatever the caller sent.
    jsonb_set(
      jsonb_set(jsonb_set(p_checkpoint, '{step}', '0'::jsonb), '{seq}', '1'::jsonb),
      '{config,maxSteps}', to_jsonb(p_max_steps)
    )
  );
end;
$function$
;

-- was enqueue_task_job(uuid,text,jsonb,timestamp with time zone)
create or replace function public.enqueue_run_job(p_task_id uuid, p_action text, p_payload jsonb DEFAULT '{}'::jsonb, p_scheduled_at timestamp with time zone DEFAULT NULL::timestamp with time zone)
 RETURNS uuid
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_uid uuid := auth.uid();
  v_is_service boolean := coalesce(auth.role(), '') = 'service_role';
  v_payload jsonb := coalesce(p_payload, '{}'::jsonb);
  v_task_user uuid;
  v_task_status text;
  v_question text;
  v_job_id uuid;
begin
  if v_uid is null and not v_is_service then
    raise exception 'not authenticated' using errcode = '42501';
  end if;

  -- `continue` is the worker's own chunk-break job; workers insert it
  -- directly as the DSN role. API callers may only start or answer.
  if p_action is null
     or p_action not in ('start', 'respond', 'continue')
     or (p_action = 'continue' and not v_is_service) then
    raise exception 'invalid job action' using errcode = '22023';
  end if;

  if jsonb_typeof(v_payload) <> 'object'
     or octet_length(v_payload::text) > 65536 then
    raise exception 'invalid job payload' using errcode = '22023';
  end if;

  -- Ownership before any lock, then the locks in 0045's order.
  select t.user_id into v_task_user from public.runs t where t.id = p_task_id;
  if not found or (not v_is_service and v_task_user is distinct from v_uid) then
    raise exception 'task not found' using errcode = 'P0002';
  end if;
  perform private.lock_task_scope(v_task_user, p_task_id);
  select t.status into v_task_status
    from public.runs t
   where t.id = p_task_id
     for no key update;
  if not found then
    raise exception 'task not found' using errcode = 'P0002';
  end if;

  if not v_is_service then
    if p_action = 'start' and (
         v_task_status <> 'queued'
         or exists (select 1 from public.run_jobs j
                     where j.run_id = p_task_id and j.action = 'start')
       ) then
      raise exception 'task cannot be started (status %)', v_task_status
        using errcode = '55000';
    end if;
    if p_action = 'respond' then
      if v_task_status <> 'paused' then
        raise exception 'task is not paused (status %)', v_task_status
          using errcode = '55000';
      end if;
      v_question := v_payload ->> 'requestId';
      if coalesce(v_question, '') = '' then
        raise exception 'requestId is required' using errcode = '22023';
      end if;
      -- One winner per question (Q58), serialised by the locks above.
      if private.question_held_by_resume(p_task_id, v_question) then
        raise exception 'task already answered by a resume run'
          using errcode = '55000';
      end if;
      if private.question_held_by_respond(p_task_id, v_question) then
        raise exception 'question already answered' using errcode = '55000';
      end if;
      if not private.task_waits_on(p_task_id, v_question) then
        raise exception 'task is not waiting on this question' using errcode = '55000';
      end if;
    end if;
    if (select count(*) from public.run_jobs j
         where j.user_id = v_uid and j.status = 'queued') >= 20 then
      raise exception 'too many queued jobs' using errcode = '54000', hint = 'job_queue';
    end if;
  end if;

  insert into public.run_jobs (
    run_id, user_id, action, payload, status, attempts, scheduled_at
  )
  values (
    p_task_id, v_task_user, p_action, v_payload, 'queued', 0,
    least(greatest(now(), coalesce(p_scheduled_at, now())), now() + interval '1 day')
  )
  returning id into v_job_id;

  return v_job_id;
end;
$function$
;

-- was mark_task_delivered(uuid)
create or replace function public.mark_task_delivered(p_task_id uuid)
 RETURNS timestamp with time zone
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
declare
  v_uid uuid := auth.uid();
  v_task public.runs;
  v_current_status text;
  v_at timestamptz;
begin
  if v_uid is null then
    raise exception 'not authenticated' using errcode = '42501';
  end if;
  perform private.lock_user_tasks(v_uid);
  select t.* into v_task
    from public.runs t
   where t.id = p_task_id and t.user_id = v_uid
     for no key update;
  if not found then
    raise exception 'task not found' using errcode = 'P0002';
  end if;
  if v_task.mode <> 'background'
     or v_task.parent_run_id is not null
     or coalesce(v_task.root_run_id, v_task.id) <> v_task.id then
    raise exception 'not a task''s root run' using errcode = '55000';
  end if;
  if v_task.result_delivered_at is not null then
    return v_task.result_delivered_at;
  end if;
  select c.status into v_current_status
    from public.runs c
   where c.id = public.task_current_run_id(v_task);
  if v_current_status is null or v_current_status not in ('done', 'failed', 'cancelled') then
    raise exception 'task has not ended' using errcode = '55000';
  end if;
  update public.runs t
     set result_delivered_at = now(), updated_at = now()
   where t.id = p_task_id and t.user_id = v_uid
  returning t.result_delivered_at into v_at;
  return v_at;
end;
$function$
;

-- was task_current_run_id(tasks)
create or replace function public.task_current_run_id(t public.runs)
 RETURNS uuid
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
  select public.task_current_run_id_by(t.id, t.user_id, t.parent_run_id, t.root_run_id);
$function$
;

-- was task_current_run_id_by(uuid,uuid,uuid,uuid)
create or replace function public.task_current_run_id_by(p_id uuid, p_user_id uuid, p_parent_task_id uuid, p_root_run_id uuid)
 RETURNS uuid
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
  select case
    when p_parent_task_id is not null then p_id
    else coalesce((
      select c.id
        from public.runs c
       where c.user_id = p_user_id
         and c.root_run_id = coalesce(p_root_run_id, p_id)
         and c.parent_run_id is null
         and public.task_run_is_current_by(
               c.id, c.user_id, c.previous_run_id, c.status, c.answers_applied_at)
       order by c.created_at desc, c.id desc
       limit 1), p_id)
  end;
$function$
;

-- was task_run_is_current(tasks)
create or replace function public.task_run_is_current(t public.runs)
 RETURNS boolean
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
  select public.task_run_is_current_by(
    t.id, t.user_id, t.previous_run_id, t.status, t.answers_applied_at);
$function$
;

-- was task_run_is_current_by(uuid,uuid,uuid,text,timestamp with time zone)
create or replace function public.task_run_is_current_by(p_id uuid, p_user_id uuid, p_previous_run_id uuid, p_status text, p_answers_applied_at timestamp with time zone)
 RETURNS boolean
 LANGUAGE sql
 STABLE
 SET search_path TO ''
AS $function$
  select (p_previous_run_id is null
          or p_status not in ('failed', 'cancelled')
          or p_answers_applied_at is not null)
     and not exists (
       select 1 from public.runs s
        where s.previous_run_id = p_id
          and s.user_id = p_user_id
          and (s.status not in ('failed', 'cancelled')
               or s.answers_applied_at is not null));
$function$
;

-- was task_worker_active_within(integer)
create or replace function public.task_worker_active_within(p_seconds integer)
 RETURNS boolean
 LANGUAGE sql
 STABLE SECURITY DEFINER
 SET search_path TO 'pg_catalog', 'public'
AS $function$
  select exists (
    select 1
    from public.run_jobs j
    where (j.status = 'running' and j.lease_expires_at > now())
       or (
         j.status in ('done', 'failed')
         and j.started_at is not null
         and j.updated_at > now() - make_interval(
           secs => least(greatest(coalesce(p_seconds, 0), 0), 86400)
         )
       )
  );
$function$
;

-- was private.tasks_guard_api_update() (its message names the table)
create or replace function private.runs_guard_api_update()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
  if current_user not in ('anon', 'authenticated') then
    return new;
  end if;
  if new.status is distinct from old.status
     and (old.status not in ('queued', 'running', 'paused')
          or new.status not in ('cancelled', 'failed')) then
    raise exception 'runs.status % -> % is not allowed', old.status, new.status
      using errcode = '42501';
  end if;
  return new;
end;
$function$
;

-- was private.tasks_run_shape() (its message names the table)
create or replace function private.runs_run_shape()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path TO ''
AS $function$
begin
  if tg_op = 'INSERT' then
    if new.thread_id is null then
      new.thread_id := new.conversation_id;
    end if;
    return new;
  end if;
  if new.mode is distinct from old.mode
     or new.thread_id is distinct from old.thread_id then
    raise exception 'runs.mode and runs.thread_id are immutable'
      using errcode = '42501';
  end if;
  return new;
end;
$function$
;
