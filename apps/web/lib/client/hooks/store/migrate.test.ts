import { describe, expect, test } from "bun:test"

import { runMigrations } from "./migrate"

/**
 * Representative coverage of the persisted-state migration chain
 * (PLAN-store-slice-split). Full coverage of all 19 steps isn't the goal
 * — these guard the transforms most likely to silently lose user data if
 * the extracted `runMigrations` ever drifts from the original inline
 * `migrate`.
 */
describe("runMigrations", () => {
  test("returns non-objects untouched", () => {
    expect(runMigrations(null, 0)).toBeNull()
    expect(runMigrations("nope", 0)).toBe("nope")
  })

  test("v<2 drops the retired panel keys", () => {
    const out = runMigrations(
      { theme: "dark", chatPanelOpen: true, editorPanelWidth: 300 },
      1
    ) as Record<string, unknown>
    expect(out.theme).toBe("dark")
    expect("chatPanelOpen" in out).toBe(false)
    expect("editorPanelWidth" in out).toBe(false)
  })

  test("v<3 backfills selectedFileIds on conversations", () => {
    const out = runMigrations(
      { conversations: [{ id: "a" }, { id: "b", selectedFileIds: ["keep"] }] },
      2
    ) as { conversations: Array<{ id: string; selectedFileIds: string[] }> }
    expect(out.conversations[0].selectedFileIds).toEqual([])
    expect(out.conversations[1].selectedFileIds).toEqual(["keep"])
  })

  test("v<13 backfills workspace.position by array index", () => {
    const out = runMigrations(
      { workspaces: [{ id: "a" }, { id: "b" }, { id: "c", position: 9 }] },
      12
    ) as { workspaces: Array<{ id: string; position: number }> }
    expect(out.workspaces.map((w) => w.position)).toEqual([0, 1, 9])
  })

  test("v<17/18 seed empty MCP + URL-bookmark slices", () => {
    const out = runMigrations({}, 16) as Record<string, unknown>
    expect(out.mcpServers).toEqual([])
    expect(out.mcpResources).toEqual([])
    expect(out.mcpResourceBindings).toEqual([])
    expect(out.conversationMcpResources).toEqual([])
    expect(out.urlBookmarks).toEqual([])
    expect(out.conversationUrlBookmarks).toEqual([])
  })

  test("v<19 folds webSearchMaxCalls into webSearchConfig.maxCalls", () => {
    const out = runMigrations(
      {
        workspaces: [{ id: "w", webSearchMaxCalls: 5 }],
        conversations: [
          { id: "c", webSearchConfig: { maxCalls: 2 }, webSearchMaxCalls: 9 },
        ],
      },
      18
    ) as {
      workspaces: Array<Record<string, unknown>>
      conversations: Array<Record<string, unknown>>
    }
    // Workspace: legacy flat number folded in.
    expect(out.workspaces[0].webSearchConfig).toEqual({ maxCalls: 5 })
    expect("webSearchMaxCalls" in out.workspaces[0]).toBe(false)
    // Conversation: existing config.maxCalls wins; legacy field dropped.
    expect(
      (out.conversations[0].webSearchConfig as { maxCalls: number }).maxCalls
    ).toBe(2)
    expect("webSearchMaxCalls" in out.conversations[0]).toBe(false)
  })

  test("v<19 folds skillPrefs.webSearchBrave=false into config", () => {
    const out = runMigrations(
      { workspaces: [{ id: "w", skillPrefs: { webSearchBrave: false } }] },
      18
    ) as { workspaces: Array<Record<string, unknown>> }
    const ws = out.workspaces[0]
    expect((ws.webSearchConfig as { brave: { enabled: boolean } }).brave.enabled).toBe(
      false
    )
    expect("webSearchBrave" in (ws.skillPrefs as Record<string, unknown>)).toBe(false)
  })
})

describe("v<22 — Conversation.systemPrompt added", () => {
  test("backfills empty systemPrompt on conversations missing it", () => {
    const out = runMigrations(
      {
        conversations: [
          { id: "c1", title: "old" },
          { id: "c2", title: "newer", systemPrompt: "already set" },
        ],
      },
      21,
    ) as { conversations: Array<Record<string, unknown>> }
    expect(out.conversations[0].systemPrompt).toBe("")
    expect(out.conversations[1].systemPrompt).toBe("already set")
  })

  test("survives missing or non-array conversations field", () => {
    expect(() => runMigrations({}, 21)).not.toThrow()
    expect(() => runMigrations({ conversations: null }, 21)).not.toThrow()
  })
})

describe("v<23 — Conversation.fileRetrievalModes added", () => {
  test("seeds empty fileRetrievalModes on conversations missing it", () => {
    const out = runMigrations(
      {
        conversations: [
          { id: "c1", title: "old" },
          {
            id: "c2",
            title: "newer",
            fileRetrievalModes: { "file-A": "rag" },
          },
        ],
      },
      22,
    ) as { conversations: Array<Record<string, unknown>> }
    expect(out.conversations[0].fileRetrievalModes).toEqual({})
    expect(out.conversations[1].fileRetrievalModes).toEqual({
      "file-A": "rag",
    })
  })

  test("repairs malformed (non-object / array) fileRetrievalModes", () => {
    const out = runMigrations(
      {
        conversations: [
          { id: "c1", fileRetrievalModes: null },
          { id: "c2", fileRetrievalModes: [1, 2, 3] },
        ],
      },
      22,
    ) as { conversations: Array<Record<string, unknown>> }
    expect(out.conversations[0].fileRetrievalModes).toEqual({})
    expect(out.conversations[1].fileRetrievalModes).toEqual({})
  })
})

describe("v<26 — editorPrefs.inlineComplete added", () => {
  test("backfills inlineComplete:false when missing", () => {
    const out = runMigrations(
      { editorPrefs: { aiReviewChanges: true } },
      25,
    ) as { editorPrefs: Record<string, unknown> }
    expect(out.editorPrefs.aiReviewChanges).toBe(true)
    expect(out.editorPrefs.inlineComplete).toBe(false)
  })

  test("preserves an existing inlineComplete value", () => {
    const out = runMigrations(
      { editorPrefs: { aiReviewChanges: false, inlineComplete: true } },
      25,
    ) as { editorPrefs: Record<string, unknown> }
    expect(out.editorPrefs.inlineComplete).toBe(true)
    expect(out.editorPrefs.aiReviewChanges).toBe(false)
  })

  test("no-op when editorPrefs is missing entirely", () => {
    expect(() => runMigrations({}, 25)).not.toThrow()
  })

  test("repairs a non-object editorPrefs by leaving it alone (defensive)", () => {
    // Defensive: a malformed prefs blob (e.g. null) shouldn't crash
    // the migration step. The slice initial value covers the user.
    expect(() =>
      runMigrations({ editorPrefs: null }, 25)
    ).not.toThrow()
  })
})

describe("v<28 — MCP App polish (resourceUri + truncated on McpAppPart)", () => {
  test("marker-only step: existing mcpApps entries pass through untouched", () => {
    // The new fields are optional; existing parts (no resourceUri /
    // truncated) keep rendering as they did, just without the
    // refresh button. The migration is a marker bump to protect
    // downgrades from silently losing a phase-3 write.
    const before = {
      conversations: [
        {
          id: "c1",
          messages: [
            {
              id: "m1",
              role: "assistant",
              mcpApps: [
                { id: "app1", serverId: "srv1", html: "<h1>old</h1>" },
              ],
            },
          ],
        },
      ],
    }
    const out = runMigrations(before, 27) as typeof before
    expect(out.conversations[0].messages[0].mcpApps).toEqual([
      { id: "app1", serverId: "srv1", html: "<h1>old</h1>" },
    ])
  })

  test("no-op when there are no conversations / no mcpApps", () => {
    expect(() => runMigrations({}, 27)).not.toThrow()
    expect(() =>
      runMigrations({ conversations: [{ id: "c1", messages: [] }] }, 27),
    ).not.toThrow()
  })
})

describe("v<37 — the chat-backend setting is removed (wave 13, Q138/Q145)", () => {
  type Out = Record<string, unknown>
  const NOTE = "backendSettingRemoved"

  test("an explicit 'ts' / 'python' / 'ts-service' that survived v36 gets the one note", () => {
    for (const value of ["ts", "python", "ts-service"]) {
      const out = runMigrations({ theme: "dark", chatBackend: value }, 36) as Out
      expect("chatBackend" in out).toBe(false)
      expect(out[NOTE]).toBe(true)
      expect(out.theme).toBe("dark")
    }
  })

  test("'agent-py (runs)' or the v36 default (null): nothing to tell", () => {
    for (const value of ["python-runs", null]) {
      const out = runMigrations({ chatBackend: value }, 36) as Out
      expect("chatBackend" in out).toBe(false)
      expect(NOTE in out).toBe(false)
    }
  })

  test("no key, or a value no build wrote: nothing to tell", () => {
    expect(runMigrations({}, 36)).toEqual({})
    expect(runMigrations({ chatBackend: "rust" }, 36)).toEqual({})
  })

  test("from v35 a stored 'ts' (which v36 moved) gets one note, not v36's notice too", () => {
    const out = runMigrations({ chatBackend: "ts" }, 35) as Out
    expect(out).toEqual({ [NOTE]: true })
    expect("chatBackendMoved" in out).toBe(false)
  })

  test("from v35 an explicit 'python' gets the note; 'python-runs' doesn't", () => {
    expect(runMigrations({ chatBackend: "python" }, 35)).toEqual({ [NOTE]: true })
    expect(runMigrations({ chatBackend: "python-runs" }, 35)).toEqual({})
  })

  test("an old browser's 'ts' (the v20 seed, which v36 moved) gets the note too", () => {
    expect(runMigrations({}, 19) as Out).toMatchObject({ [NOTE]: true })
    expect("chatBackend" in (runMigrations({}, 19) as Out)).toBe(false)
  })

  test("already-v37 state is not touched", () => {
    expect(runMigrations({ chatBackend: "ts" }, 37)).toEqual({ chatBackend: "ts" })
  })
})

describe("v<38 — a chat's agent (harness trials wave 3)", () => {
  type Conv = { id: string; runAgent?: unknown }
  const convs = (out: unknown) => (out as { conversations: Conv[] }).conversations

  test("a valid agent id is kept; standard, empty or non-string values go (absent = the native agent)", () => {
    const out = runMigrations(
      {
        conversations: [
          { id: "a", runAgent: "deep" },
          { id: "b", runAgent: "standard" },
          { id: "c", runAgent: "" },
          { id: "d", runAgent: 7 },
          { id: "e" },
        ],
      },
      37,
    )
    expect(convs(out)).toEqual([{ id: "a", runAgent: "deep" }, { id: "b" }, { id: "c" }, { id: "d" }, { id: "e" }])
  })

  test("conversations that aren't an array pass through", () => {
    expect(runMigrations({ conversations: "x" }, 37)).toEqual({ conversations: "x" })
  })

  test("already-v38 state is not touched", () => {
    expect(runMigrations({ conversations: [{ id: "b", runAgent: "" }] }, 38)).toEqual({
      conversations: [{ id: "b", runAgent: "" }],
    })
  })
})

describe("v<39 — Files / Links / MCP tabs became Sources (right rail D4)", () => {
  test("each retired tab id lands on 'sources'", () => {
    for (const tab of ["files", "links", "mcp"]) {
      expect(runMigrations({ resourcesSidebarTab: tab, theme: "dark" }, 38)).toEqual({
        resourcesSidebarTab: "sources",
        theme: "dark",
      })
    }
  })

  test("every other tab id is left alone by v39", () => {
    for (const tab of ["project", "sources"]) {
      expect(runMigrations({ resourcesSidebarTab: tab }, 38)).toEqual({ resourcesSidebarTab: tab })
    }
    // v39 leaves these alone too; v40 and v41, run in the same pass, move
    // them ('skills' → 'tools', 'notes' / 'artifacts' / 'pins' → 'saved').
    expect(runMigrations({ resourcesSidebarTab: "skills" }, 38)).toEqual({ resourcesSidebarTab: "tools" })
    for (const tab of ["notes", "artifacts", "pins"]) {
      expect(runMigrations({ resourcesSidebarTab: tab }, 38)).toEqual({ resourcesSidebarTab: "saved" })
    }
  })

  test("no saved tab: nothing is added", () => {
    expect(runMigrations({ theme: "dark" }, 38)).toEqual({ theme: "dark" })
  })

  test("an old browser's v6 seed ('files') ends on 'sources'", () => {
    const out = runMigrations({}, 5) as Record<string, unknown>
    expect(out.resourcesSidebarTab).toBe("sources")
  })

  test("already-v39 state is not touched", () => {
    expect(runMigrations({ resourcesSidebarTab: "files" }, 39)).toEqual({ resourcesSidebarTab: "files" })
  })
})

describe("v<40 — the old Skills tab (tool switches) became Tools (right rail D4)", () => {
  test("a saved 'skills' tab lands on 'tools'", () => {
    expect(runMigrations({ resourcesSidebarTab: "skills", theme: "dark" }, 39)).toEqual({
      resourcesSidebarTab: "tools",
      theme: "dark",
    })
  })

  test("every other tab id is left alone by v40", () => {
    for (const tab of ["sources", "project", "tools"]) {
      expect(runMigrations({ resourcesSidebarTab: tab }, 39)).toEqual({ resourcesSidebarTab: tab })
    }
    // v40 leaves these alone too; v41, run in the same pass, moves them.
    for (const tab of ["notes", "artifacts", "pins"]) {
      expect(runMigrations({ resourcesSidebarTab: tab }, 39)).toEqual({ resourcesSidebarTab: "saved" })
    }
  })

  test("no saved tab: nothing is added", () => {
    expect(runMigrations({ theme: "dark" }, 39)).toEqual({ theme: "dark" })
  })

  test("already-v40 state is not touched: 'skills' is the user skills tab", () => {
    expect(runMigrations({ resourcesSidebarTab: "skills" }, 40)).toEqual({ resourcesSidebarTab: "skills" })
  })
})

describe("v<41 — Notes / Artifacts / Pins became Saved; the artifact tick goes (right rail wave 2)", () => {
  test("each retired tab id lands on 'saved'", () => {
    for (const tab of ["notes", "artifacts", "pins"]) {
      expect(runMigrations({ resourcesSidebarTab: tab, theme: "dark" }, 40)).toEqual({
        resourcesSidebarTab: "saved",
        theme: "dark",
      })
    }
  })

  test("every other tab id is left alone", () => {
    for (const tab of ["sources", "tools", "skills", "project", "saved"]) {
      expect(runMigrations({ resourcesSidebarTab: tab }, 40)).toEqual({ resourcesSidebarTab: tab })
    }
  })

  test("an older browser's Links tab still ends on 'sources', its Skills tab on 'tools', its Pins tab on 'saved'", () => {
    expect(runMigrations({ resourcesSidebarTab: "links" }, 38)).toEqual({ resourcesSidebarTab: "sources" })
    expect(runMigrations({ resourcesSidebarTab: "skills" }, 38)).toEqual({ resourcesSidebarTab: "tools" })
    expect(runMigrations({ resourcesSidebarTab: "pins" }, 38)).toEqual({ resourcesSidebarTab: "saved" })
  })

  test("selectedArtifactIds is cleared, and nothing starts being sent", () => {
    const out = runMigrations(
      {
        conversations: [
          { id: "a", selectedArtifactIds: ["art-1", "art-2"], selectedFileIds: ["f"] },
          { id: "b", selectedFileIds: [] },
        ],
      },
      40,
    ) as { conversations: Record<string, unknown>[] }
    expect(out.conversations).toEqual([
      { id: "a", selectedFileIds: ["f"] },
      { id: "b", selectedFileIds: [] },
    ])
    // The old ticks are not carried into Use in chat's links.
    for (const c of out.conversations) {
      expect("savedItemIds" in c).toBe(false)
      expect("selectedSavedItemIds" in c).toBe(false)
    }
  })

  test("a stray persisted pins key goes; no saved tab adds nothing", () => {
    expect(runMigrations({ pinnedExplanations: [{ id: "p" }], theme: "dark" }, 40)).toEqual({ theme: "dark" })
  })

  test("already-v41 state is not touched", () => {
    const state = { resourcesSidebarTab: "notes", conversations: [{ id: "a", selectedArtifactIds: ["x"] }] }
    expect(runMigrations(structuredClone(state), 41)).toEqual(state)
  })
})

describe("v<42 — the native agent's id became `native` (harness trials H38)", () => {
  type Conv = { id: string; title?: string; runAgent?: unknown }
  const convs = (out: unknown) => (out as { conversations: Conv[] }).conversations

  test("a saved `standard` or `native` goes (absent = native); other agents stay", () => {
    const out = runMigrations(
      {
        conversations: [
          { id: "a", runAgent: "standard" },
          { id: "b", runAgent: "native" },
          { id: "c", runAgent: "deep" },
          { id: "d", runAgent: "claude-sdk" },
          { id: "e" },
        ],
      },
      41,
    )
    expect(convs(out)).toEqual([
      { id: "a" },
      { id: "b" },
      { id: "c", runAgent: "deep" },
      { id: "d", runAgent: "claude-sdk" },
      { id: "e" },
    ])
  })

  test("the rest of a conversation is kept", () => {
    const out = runMigrations({ conversations: [{ id: "a", title: "t", runAgent: "standard" }] }, 41)
    expect(convs(out)).toEqual([{ id: "a", title: "t" }])
  })

  test("conversations that aren't an array pass through", () => {
    expect(runMigrations({ conversations: "x" }, 41)).toEqual({ conversations: "x" })
  })

  test("already-v42 state is not touched", () => {
    const state = { conversations: [{ id: "a", runAgent: "standard" }] }
    expect(runMigrations(structuredClone(state), 42)).toEqual(state)
  })
})
