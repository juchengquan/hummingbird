-- The right rail's Saved tab (wave 2 of docs/PLAN-right-rail.md, R7 + R8).
--
--   * `notes.kind` — `'note'` (every row so far: a free-form note or a
--     message bookmark) or `'explained'`: an answer from the Explain
--     popover pinned as a note (R8), its body the explanation and its web
--     sources, anchored to the message it explains (`message_id`). The
--     session-only pins it replaces were never stored.
--   * `conversations.saved_item_ids` — the saved items (artifact or note
--     ids; the two tables' uuids don't collide) this chat uses: **Use in
--     chat** (R7) puts one in the chat's Sources as a live link, and each
--     turn sends its latest text. `selected_saved_item_ids` is the ticked
--     subset (ticked when added; unticking keeps the row in Sources).
--     Like `selected_url_bookmark_ids` (0006) and
--     `selected_mcp_resource_ids` (0005): plain `uuid[]` with no FK, so
--     0031's fk-ownership policies have nothing to check — an id that
--     isn't the user's own item resolves to nothing in the browser, which
--     is the only reader (agent-py never reads these columns).
--
-- `notes` and `conversations` have own-row RLS (0002) and no column
-- grants, so the owner reads and writes the new columns and no one else
-- does; no GRANT is needed.
--
-- Existing rows: `kind` defaults to `'note'`, the arrays to `'{}'` — a
-- metadata-only change in Postgres 11+ (constant defaults, no rewrite).
-- A browser from before this keeps working: it never names the new
-- columns, so its notes are written as `'note'` and its conversation
-- upserts leave the arrays alone.
--
-- Rollback (stop browsers on the new build first):
--
--   alter table public.conversations drop column if exists selected_saved_item_ids;
--   alter table public.conversations drop column if exists saved_item_ids;
--   alter table public.notes drop column if exists kind;
--
-- Idempotent: `add column if not exists`, the check named and re-added.

alter table public.notes
  add column if not exists kind text not null default 'note';

alter table public.notes drop constraint if exists notes_kind_check;
alter table public.notes
  add constraint notes_kind_check check (kind in ('note', 'explained'));

comment on column public.notes.kind is
  'note (free-form or a message bookmark) or explained (an Explain answer pinned as a note, anchored to its message) — 0053.';

alter table public.conversations
  add column if not exists saved_item_ids uuid[] not null default '{}',
  add column if not exists selected_saved_item_ids uuid[] not null default '{}';

comment on column public.conversations.saved_item_ids is
  'Saved items (artifact or note ids) this chat uses via Use in chat; each turn sends their latest text (0053).';
comment on column public.conversations.selected_saved_item_ids is
  'The ticked subset of saved_item_ids (0053).';
