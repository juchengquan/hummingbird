import { describe, expect, test } from "bun:test"

import type { AppState } from "../use-store"
import { partializeState } from "./persist"
import { STORE_VERSION } from "./migrate"

/**
 * The persisted-shape contract (PLAN-store-slice-split, hard constraint
 * #1). Users have months of data under `hummingbird-storage` at the
 * current `STORE_VERSION`. The slice split must not change which keys
 * persist or the version number without a matching migration step.
 *
 * This pins the exact set of persisted keys. If you add/remove a key to
 * `partializeState`, this test fails on purpose — update it together
 * with a `runMigrations` step and a `STORE_VERSION` bump.
 */
const EXPECTED_PERSISTED_KEYS = [
  "theme",
  "colorScheme",
  "activeView",
  "workspaces",
  "activeWorkspaceId",
  "resources",
  "conversationFiles",
  "mcpServers",
  "mcpResources",
  "mcpResourceBindings",
  "conversationMcpResources",
  "urlBookmarks",
  "conversationUrlBookmarks",
  "conversations",
  "activeConversationId",
  "files",
  "chatModel",
  "chatReasoningEffort",
  "customInstructionsAbout",
  "customInstructionsStyle",
  "memoryEnabled",
  "notes",
  "artifacts",
  "documents",
  "activeDocumentId",
  "resourcesSidebarOpen",
  "resourcesSidebarTab",
  "tasksPanelOpen",
  "sidebarWidth",
  "resourcesSidebarWidth",
  "editorPrefs",
  "localOnlyMode",
  "localFilesOnly",
  "verifyCitations",
  "prompts",
  "agents",
  "activeAgentId",
  "userSkills",
  "projectTasks",
].sort()

describe("partializeState — frozen persisted shape", () => {
  test("persists exactly the expected key set", () => {
    // A sentinel value per persisted key plus a couple of runtime-only
    // keys that must NOT survive partialize.
    const fakeState = {
      theme: "dark",
      colorScheme: "default",
      activeView: "workspaces",
      workspaces: [],
      activeWorkspaceId: "default",
      resources: [],
      conversationFiles: [],
      mcpServers: [],
      mcpResources: [],
      mcpResourceBindings: [],
      conversationMcpResources: [],
      urlBookmarks: [],
      conversationUrlBookmarks: [],
      conversations: [],
      activeConversationId: null,
      files: [],
      chatModel: "x",
      chatReasoningEffort: null,
      customInstructionsAbout: "",
      customInstructionsStyle: "",
      memoryEnabled: false,
      notes: [],
      artifacts: [],
      documents: [],
      activeDocumentId: null,
      resourcesSidebarOpen: true,
      resourcesSidebarTab: "sources",
      tasksPanelOpen: false,
      sidebarWidth: 256,
      resourcesSidebarWidth: 272,
      editorPrefs: { aiReviewChanges: true, inlineComplete: false },
      localOnlyMode: false,
      localFilesOnly: false,
      verifyCitations: false,
      chatBackend: "ts",
      chatBackendExplicit: true,
      backendSettingRemoved: true,
      prompts: [],
      agents: [],
      activeAgentId: null,
      userSkills: [],
      projectTasks: [],
      // Runtime-only — must be excluded:
      pendingChatInput: "leaked?",
      streamingContent: "leaked?",
      typingConversationIds: ["leaked?"],
      streamingConversationIds: ["leaked?"],
      savedFilter: "explained",
      savedFocusId: "leaked?",
      pendingSelectionAction: { type: "quote", text: "leaked?" },
      editorReloadToken: 7,
      sessionModelOverridden: true,
    } as unknown as AppState

    const persisted = partializeState(fakeState)
    expect(Object.keys(persisted).sort()).toEqual(EXPECTED_PERSISTED_KEYS)

    // Spot-check the explicit exclusions.
    expect("pendingChatInput" in persisted).toBe(false)
    expect("savedFilter" in persisted).toBe(false)
    expect("savedFocusId" in persisted).toBe(false)
    expect("streamingContent" in persisted).toBe(false)
    expect("streamingConversationIds" in persisted).toBe(false)
    expect("editorReloadToken" in persisted).toBe(false)

    // `theme` must stay the FIRST key: the pre-paint theme script reads
    // it by prefix without parsing the blob (`shared/persisted-theme`).
    expect(Object.keys(persisted)[0]).toBe("theme")
  })

  test("STORE_VERSION is pinned (bump only with a migration step)", () => {
    // v32: file blob fields → IndexedDB. v33: inline `data:` URLs on
    // message generated images / files → IndexedDB (`hb-blob:` refs in
    // the persisted copy). v34: an image / file artifact's inline
    // `storagePath` → the same IndexedDB store (shared with its source
    // item). v35: `chatBackend` widened to `'python-runs'` ("agent-py
    // (runs)"). None of them changed the persisted KEY set.
    // v36: `chatBackend` may be persisted as null — unset, follow the
    // deploy (wave 11, Q110). Same key set.
    // v37: `chatBackend` is removed (wave 13, Q145) — the one key change.
    // v38: a conversation may carry `runAgent` (the chat's agent, harness
    // trials wave 3) — inside `conversations`, so the key set is unchanged.
    // v39: `resourcesSidebarTab` 'files' / 'links' / 'mcp' → 'sources'
    // (right rail wave 1, D4). Same key set.
    // v40: `resourcesSidebarTab` 'skills' → 'tools' (right rail wave 3, D4;
    // 'skills' now names the user skills tab). Same key set.
    // v41: `resourcesSidebarTab` 'notes' / 'artifacts' / 'pins' → 'saved';
    // a conversation's `selectedArtifactIds` goes and it may carry
    // `savedItemIds` / `selectedSavedItemIds` (right rail wave 2) — inside
    // `conversations`, so the key set is unchanged.
    // v42: a conversation's saved `runAgent` `standard` / `native` goes
    // (the native agent's id became `native`, harness trials H38) —
    // inside `conversations`, so the key set is unchanged.
    expect(STORE_VERSION).toBe(42)
  })

  test("v41: a conversation's Use in chat links persist with it", () => {
    const conversations = [
      { id: "c", messages: [], savedItemIds: ["a", "n"], selectedSavedItemIds: ["n"] },
    ]
    const persisted = partializeState({ conversations, files: [], artifacts: [] } as unknown as AppState)
    expect(persisted.conversations[0].savedItemIds).toEqual(["a", "n"])
    expect(persisted.conversations[0].selectedSavedItemIds).toEqual(["n"])
  })

  test("v38: a conversation's agent persists with it", () => {
    const conversations = [{ id: "c", messages: [], runAgent: "stub-alt" }]
    const persisted = partializeState({ conversations, files: [], artifacts: [] } as unknown as AppState)
    expect(persisted.conversations[0].runAgent).toBe("stub-alt")
  })

  test("v34: artifact references persist only once IndexedDB confirms; inline values verbatim", () => {
    const img = "data:image/png;base64,AAAA"
    const artifacts = [
      { id: "a1", kind: "image", storagePath: img },
      { id: "a2", kind: "file", storagePath: "https://x.test/a.csv" },
      { id: "a3", kind: "code", storagePath: null },
      // A reference whose bytes this process doesn't hold: kept as-is.
      { id: "a4", kind: "image", storagePath: "hb-blob:m/i" },
    ]
    const persisted = partializeState({
      conversations: [],
      files: [],
      artifacts,
    } as unknown as AppState)
    // Nothing to inflate → the array passes through untouched.
    expect(persisted.artifacts).toBe(artifacts as unknown as AppState["artifacts"])
  })

  test("v33: message generated data: URLs persist verbatim until IndexedDB confirms them", () => {
    const img = "data:image/png;base64,AAAA"
    const conversations = [
      {
        id: "c",
        messages: [
          {
            id: "m",
            generatedImages: [{ id: "i", url: img }],
            generatedFiles: [{ id: "f", url: "https://x.test/a.csv" }],
          },
        ],
      },
    ]
    const persisted = partializeState({ conversations, files: [], artifacts: [] } as unknown as AppState)
    // Nothing is durable in this process → the array passes through untouched.
    expect(persisted.conversations).toBe(conversations as unknown as AppState["conversations"])
  })
})
