import { afterEach, describe, expect, test } from "bun:test"

import type { AppSupabaseClient } from "@/client/supabase/client"

import { isMissing0053Column, without0053Columns } from "./saved-items-columns"
import { configureSync, enqueue, resetSyncQueue, whenDrained } from "./sync-queue"

const missing = (column: string, table: string) => ({
  code: "PGRST204",
  message: `Could not find the '${column}' column of '${table}' in the schema cache`,
})

afterEach(() => {
  configureSync({ client: null, userId: null })
  resetSyncQueue()
})

describe("a database without 0053", () => {
  test("only those columns, on their tables, count", () => {
    expect(isMissing0053Column("conversations", missing("saved_item_ids", "conversations"))).toBe(true)
    expect(isMissing0053Column("conversations", missing("selected_saved_item_ids", "conversations"))).toBe(true)
    expect(isMissing0053Column("notes", missing("kind", "notes"))).toBe(true)
    expect(isMissing0053Column("artifacts", missing("kind", "artifacts"))).toBe(false)
    expect(isMissing0053Column("notes", { code: "23514", message: "'kind'" })).toBe(false)
    expect(isMissing0053Column("notes", null)).toBe(false)
  })

  test("drops both of a conversation's columns at once", () => {
    const row: Record<string, unknown> = { id: "c", title: "t", saved_item_ids: [], selected_saved_item_ids: [] }
    expect(without0053Columns("conversations", row)).toEqual({ id: "c", title: "t" })
  })

  test("the queue uploads a conversation and a note without them instead of dropping them", async () => {
    const saved: Array<[string, Record<string, unknown>]> = []
    const client = {
      from: (table: string) => ({
        upsert: async (row: Record<string, unknown>) => {
          if (table === "conversations" && "saved_item_ids" in row) {
            return { error: missing("saved_item_ids", table) }
          }
          if (table === "notes" && "kind" in row) return { error: missing("kind", table) }
          saved.push([table, row])
          return { error: null }
        },
      }),
    } as unknown as AppSupabaseClient
    configureSync({ client, userId: "user-a" })
    enqueue({
      kind: "upsert",
      target: "conversations",
      row: { id: "c1", title: "Chat", saved_item_ids: ["n1"], selected_saved_item_ids: ["n1"] },
    })
    enqueue({ kind: "upsert", target: "notes", row: { id: "n1", body: "b", kind: "explained" } })
    await whenDrained()
    expect(saved).toEqual([
      ["conversations", { id: "c1", title: "Chat", user_id: "user-a" }],
      ["notes", { id: "n1", body: "b", user_id: "user-a" }],
    ])
  })
})
