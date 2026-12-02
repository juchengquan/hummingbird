/**
 * Which workspace's settings sheet is open, and at which section. One
 * sheet for the whole app (`WorkspaceSettingsHost`, mounted by the
 * dashboard), so anything can open it: the workspaces screen's Settings
 * buttons, and the right rail's Tools tab ("Manage connections…" opens it
 * at the MCP section, docs/PLAN-right-rail.md R3). Not persisted.
 */

import { create } from "zustand"

/** A section the sheet can be opened at (scrolled into view). */
export type WorkspaceSettingsSection = "mcp"

export interface WorkspaceSettingsTarget {
  workspaceId: string
  section?: WorkspaceSettingsSection
}

interface WorkspaceSettingsStore {
  target: WorkspaceSettingsTarget | null
  open: (target: WorkspaceSettingsTarget) => void
  close: () => void
}

export const useWorkspaceSettings = create<WorkspaceSettingsStore>((set) => ({
  target: null,
  open: (target) => set({ target }),
  close: () => set({ target: null }),
}))

export function openWorkspaceSettings(
  workspaceId: string,
  section?: WorkspaceSettingsSection
) {
  useWorkspaceSettings.getState().open(section ? { workspaceId, section } : { workspaceId })
}
