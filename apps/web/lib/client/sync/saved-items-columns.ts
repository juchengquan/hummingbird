import "client-only"

/**
 * Migration 0053's columns (the right rail's Saved tab, wave 2):
 * `conversations.saved_item_ids` / `selected_saved_item_ids` and
 * `notes.kind`. Against a database without them PostgREST refuses the
 * whole upsert and the sync queue would drop the row — a conversation's
 * title and ticks, a note's body — so the writers send it again without
 * them, as for 0044's `turn_persona` (`turn-persona-column.ts`): the row
 * syncs, Use in chat's links and the "explained" kind stay on this device.
 */

const COLUMNS_0053: Readonly<Record<string, readonly string[]>> = {
  conversations: ["saved_item_ids", "selected_saved_item_ids"],
  notes: ["kind"],
}

export function isMissing0053Column(
  table: string,
  error: { code?: string; message?: string } | null | undefined,
): boolean {
  const columns = COLUMNS_0053[table]
  if (!columns || error?.code !== "PGRST204") return false
  const message = error.message ?? ""
  return columns.some((c) => message.includes(`'${c}'`))
}

export function without0053Columns<R>(table: string, row: R): R {
  const copy = { ...row } as Record<string, unknown>
  for (const c of COLUMNS_0053[table] ?? []) delete copy[c]
  return copy as R
}
