"use client"

import { useState, useEffect, useCallback } from "react"
import { LogIn, LogOut, Loader2, CloudOff, Cloud, HardDrive, Trash2, Sun, Moon, Monitor, Wand2, ShieldCheck, Sparkles, Brain, Settings } from "lucide-react"
import { toast } from "sonner"
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover"
import { Button } from "@/components/ui/button"
import { Switch } from "@/components/ui/switch"
import { AuthDialog } from "@/components/auth/auth-dialog"
import { CustomInstructionsDialog } from "@/components/chat/custom-instructions-dialog"
import { MemoryPanel } from "@/components/chat/memory-panel"
import { useAuth } from "@/client/hooks/use-auth"
import { useSyncEnabled } from "@/client/hooks/use-sync-enabled"
import { useBackendRemovedNotice } from "@/client/hooks/use-backend-removed-notice"
import { writeMemoryEnabled } from "@/client/supabase/memory"
import { useStore } from "@/client/hooks/use-store"
import type { ColorScheme, Theme } from "@/client/hooks/store/slices/ui"
import { useSidebar } from "@/components/ui/sidebar"
import { cn } from "@/shared/utils"
import { clearAll, estimateUsage } from "@/client/files/local-store"
import { formatFileSize } from "@/client/file-utils"

/**
 * Sidebar footer auth + local-mode surface.
 *
 * Five visual states:
 * 1. `loading`          → spinner.
 * 2. `unconfigured`     → "Local only" badge (Supabase isn't set up at all) + "Settings".
 * 3. `signed-out`       → "Sign in" button + "Settings". Local mode is implicit.
 * 4. `signed-in`        → avatar + email, popover has sign-out + local-mode toggle.
 * 5. `signed-in` + opt-out → avatar + email + CloudOff icon, popover toggle reads "Resume cloud sync".
 *
 * The browser-side settings (`BrowserSettings`: editor + citation toggles,
 * colour scheme, theme, help, local cache, custom instructions) live in
 * the browser, so states 2 and 3 get them too, from a "Settings" popover.
 * Cloud sync, file sync, memory and sign-out stay in the signed-in one.
 */
export function AccountMenu() {
  const { status, user, signOut } = useAuth()
  useBackendRemovedNotice()
  const localOnlyMode = useStore((s) => s.localOnlyMode)
  const setLocalOnlyMode = useStore((s) => s.setLocalOnlyMode)
  const localFilesOnly = useStore((s) => s.localFilesOnly)
  const setLocalFilesOnly = useStore((s) => s.setLocalFilesOnly)
  const inlineComplete = useStore((s) => s.editorPrefs.inlineComplete)
  const setEditorPref = useStore((s) => s.setEditorPref)
  const verifyCitations = useStore((s) => s.verifyCitations)
  const setVerifyCitations = useStore((s) => s.setVerifyCitations)
  const memoryEnabled = useStore((s) => s.memoryEnabled)
  const setMemoryEnabled = useStore((s) => s.setMemoryEnabled)
  // Non-null only when signed in AND cloud sync is on — drives the
  // best-effort write-through of the toggle to the user's profile row.
  const { userId } = useSyncEnabled()
  const theme = useStore((s) => s.theme)
  const setTheme = useStore((s) => s.setTheme)
  const colorScheme = useStore((s) => s.colorScheme)
  const setColorScheme = useStore((s) => s.setColorScheme)
  const { state } = useSidebar()
  const collapsed = state === "collapsed"
  const [dialogOpen, setDialogOpen] = useState(false)
  const [ciOpen, setCiOpen] = useState(false)
  const [memoryOpen, setMemoryOpen] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [usage, setUsage] = useState<number | null>(null)

  // Refresh storage usage whenever the menu opens.
  useEffect(() => {
    if (!menuOpen) return
    let cancelled = false
    void estimateUsage().then((est) => {
      if (!cancelled) setUsage(est?.usage ?? 0)
    })
    return () => {
      cancelled = true
    }
  }, [menuOpen])

  const handleToggleLocalFiles = useCallback(() => {
    const next = !localFilesOnly
    setLocalFilesOnly(next)
    if (!next) {
      toast.message("Files now sync to Supabase Storage", {
        description: "Existing local files stay on this device. New uploads will sync.",
      })
    } else {
      toast.message("New uploads will stay on this device", {
        description: "Extracted text still syncs — only the raw blob stays local.",
      })
    }
  }, [localFilesOnly, setLocalFilesOnly])

  // Toggle cross-conversation memory: update local state immediately,
  // then best-effort write-through to the user's profile row (mirrors the
  // custom-instructions write). Not awaited — local state is authoritative.
  const handleToggleMemory = useCallback(
    (next: boolean) => {
      setMemoryEnabled(next)
      if (userId) void writeMemoryEnabled(userId, next)
    },
    [setMemoryEnabled, userId]
  )

  const handleClearCache = useCallback(async () => {
    await clearAll()
    setUsage(0)
    toast.success("Cleared local file cache")
  }, [])

  if (status === "loading") {
    return (
      <div className="flex items-center justify-center w-full h-7">
        <Loader2 size={14} className="animate-spin text-[var(--muted-foreground)]" />
      </div>
    )
  }

  // Everything `BrowserSettings` holds is stored in this browser, so it is
  // offered whether or not the user is signed in.
  const browserSettings = (extraToggles?: React.ReactNode, extraActions?: React.ReactNode) => (
    <BrowserSettings
      inlineComplete={inlineComplete}
      onInlineComplete={(v) => setEditorPref("inlineComplete", v)}
      verifyCitations={verifyCitations}
      onVerifyCitations={setVerifyCitations}
      colorScheme={colorScheme}
      onColorScheme={setColorScheme}
      theme={theme}
      onTheme={setTheme}
      usage={usage}
      onClearCache={handleClearCache}
      onCustomInstructions={() => {
        // Close the popover first, then open the dialog as a sibling
        // outside PopoverContent — opening a dialog inside a popover that
        // is unmounting fights over focus.
        setMenuOpen(false)
        setCiOpen(true)
      }}
      extraToggles={extraToggles}
      extraActions={extraActions}
    />
  )

  // States 2 and 3: a gear button with the browser-side settings.
  const settingsPopover = (
    <Popover open={menuOpen} onOpenChange={setMenuOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className="w-full justify-start gap-2 h-7 px-2 text-xs"
          aria-label="Settings"
          title="Settings"
        >
          <Settings size={14} />
          {!collapsed && <span>Settings</span>}
        </Button>
      </PopoverTrigger>
      <PopoverContent side="right" align="start" className="w-64 p-1">
        {browserSettings()}
      </PopoverContent>
    </Popover>
  )

  if (status === "unconfigured") {
    // No Supabase configured at runtime — show a static badge so users know
    // their data isn't being synced anywhere.
    return (
      <>
        <div
          className="w-full inline-flex items-center gap-1.5 h-7 px-2 text-xs text-[var(--muted-foreground)]"
          title="Supabase isn't configured. All data stays in this browser."
        >
          <CloudOff size={14} />
          {!collapsed && <span>Local only</span>}
        </div>
        {settingsPopover}
        <CustomInstructionsDialog open={ciOpen} onClose={() => setCiOpen(false)} />
      </>
    )
  }

  if (status === "signed-out") {
    return (
      <>
        <Button
          variant="ghost"
          size="sm"
          onClick={() => setDialogOpen(true)}
          className="w-full justify-start gap-2 h-7 px-2 text-xs"
          aria-label="Sign in"
        >
          <LogIn size={14} />
          {!collapsed && <span>Sign in</span>}
        </Button>
        {settingsPopover}
        <AuthDialog open={dialogOpen} onOpenChange={setDialogOpen} />
        <CustomInstructionsDialog open={ciOpen} onClose={() => setCiOpen(false)} />
      </>
    )
  }

  const email = user?.email ?? "Account"
  const initial = email.charAt(0).toUpperCase()

  return (
    <>
    <Popover open={menuOpen} onOpenChange={setMenuOpen}>
      <PopoverTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          className="w-full justify-start gap-2 h-7 px-2 text-xs"
          aria-label="Account menu"
          title={localOnlyMode ? "Local-only mode is on — cloud sync paused" : email}
        >
          <div className="relative shrink-0">
            <div className="w-5 h-5 rounded-full bg-[var(--primary)] text-[var(--primary-foreground)] flex items-center justify-center text-[10px] font-semibold">
              {initial}
            </div>
            {localOnlyMode && (
              <span
                aria-hidden
                className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full bg-[var(--background)] flex items-center justify-center"
              >
                <CloudOff size={8} className="text-[var(--muted-foreground)]" />
              </span>
            )}
          </div>
          {!collapsed && (
            <span
              className={cn(
                "truncate",
                localOnlyMode && "text-[var(--muted-foreground)]"
              )}
            >
              {email}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent side="right" align="start" className="w-64 p-1">
        <div className="px-2 py-1.5 border-b mb-1">
          <p className="text-xs text-[var(--muted-foreground)]">Signed in as</p>
          <p className="text-sm truncate" title={email}>{email}</p>
          {localOnlyMode && (
            <p className="mt-1 text-[10px] text-[var(--muted-foreground)] inline-flex items-center gap-1">
              <CloudOff size={10} />
              Local only — cloud sync paused
            </p>
          )}
        </div>
        {/* Cloud sync toggle. `localOnlyMode === true` means sync is OFF,
            so the switch shows the inverse for clarity ("on" = sync on). */}
        <ToggleRow
          icon={localOnlyMode ? CloudOff : Cloud}
          label="Cloud sync"
          description={
            localOnlyMode
              ? "Paused — changes stay on this device and upload when you resume"
              : "Workspaces, chats, files sync to Supabase"
          }
          checked={!localOnlyMode}
          onCheckedChange={(v) => setLocalOnlyMode(!v)}
          ariaLabel={
            localOnlyMode
              ? "Resume cloud sync"
              : "Pause cloud sync (use local only)"
          }
        />
        {/* File-blob sync. `localFilesOnly === true` means raw blobs
            stay local; extracted text still syncs either way. */}
        <ToggleRow
          icon={HardDrive}
          label="Sync files to cloud"
          description={
            localFilesOnly
              ? "Raw files stay on this device · extracted text still syncs"
              : "Raw files upload to Supabase Storage"
          }
          checked={!localFilesOnly}
          onCheckedChange={() => handleToggleLocalFiles()}
          ariaLabel={
            localFilesOnly
              ? "Resume uploading raw files to cloud"
              : "Stop uploading raw files (keep them on this device)"
          }
        />
        {browserSettings(
          <>
            {/* Cross-conversation memory opt-in. Off by default; signed-in
                only. When on, durable facts about the user are auto-distilled
                after each turn and injected into every chat. Manage them via
                the "Memory" entry below. See the memory Slice-1 plan. */}
            <ToggleRow
              icon={Brain}
              label="Enable memory"
              description={
                memoryEnabled
                  ? "Durable facts are remembered across chats · manage below"
                  : "Off · enable to let the assistant remember facts about you"
              }
              checked={memoryEnabled}
              onCheckedChange={(v) => handleToggleMemory(v)}
              ariaLabel={
                memoryEnabled
                  ? "Disable cross-conversation memory"
                  : "Enable cross-conversation memory"
              }
            />
          </>,
          <>
            {/* Manage cross-conversation memory. Signed-in only (this entry
                lives in the signed-in popover). Close the popover first, then
                open the dialog as a sibling outside PopoverContent — same
                focus/unmount dance as the custom-instructions entry. */}
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setMenuOpen(false)
                setMemoryOpen(true)
              }}
              className="w-full justify-start gap-2"
            >
              <Brain size={14} />
              <span>Memory</span>
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setMenuOpen(false)
                void signOut()
              }}
              className="w-full justify-start gap-2"
            >
              <LogOut size={14} />
              <span>Sign out</span>
            </Button>
          </>
        )}
      </PopoverContent>
    </Popover>
    <CustomInstructionsDialog open={ciOpen} onClose={() => setCiOpen(false)} />
    <MemoryPanel open={memoryOpen} onClose={() => setMemoryOpen(false)} />
    </>
  )
}

/**
 * The settings stored in this browser: the editor's ghost text, citation
 * verification, colour scheme, theme, help, the local file cache and
 * custom instructions. Shown in every account-menu state that has a
 * menu; the signed-in popover slots its account toggles in after the
 * citation toggle (`extraToggles`) and its account actions after custom
 * instructions (`extraActions`).
 */
function BrowserSettings({
  inlineComplete,
  onInlineComplete,
  verifyCitations,
  onVerifyCitations,
  colorScheme,
  onColorScheme,
  theme,
  onTheme,
  usage,
  onClearCache,
  onCustomInstructions,
  extraToggles,
  extraActions,
}: {
  inlineComplete: boolean
  onInlineComplete: (value: boolean) => void
  verifyCitations: boolean
  onVerifyCitations: (value: boolean) => void
  colorScheme: ColorScheme
  onColorScheme: (value: ColorScheme) => void
  theme: Theme
  onTheme: (value: Theme) => void
  usage: number | null
  onClearCache: () => void
  onCustomInstructions: () => void
  extraToggles?: React.ReactNode
  extraActions?: React.ReactNode
}) {
  return (
    <>
      {/* Inline editor autocomplete (ghost text). Off by default per
          `docs/PLAN-inline-autocomplete.md` — ghost text is
          opinionated and adds per-keystroke cost. Plate's Copilot
          plugin honours this synchronously via its `triggerQuery`. */}
      <ToggleRow
        icon={Wand2}
        label="Inline autocomplete"
        description={
          inlineComplete
            ? "Editor shows ghost-text suggestions · Tab to accept"
            : "Editor stays quiet · enable for as-you-type suggestions"
        }
        checked={inlineComplete}
        onCheckedChange={onInlineComplete}
        ariaLabel={
          inlineComplete
            ? "Disable editor inline autocomplete"
            : "Enable editor inline autocomplete"
        }
      />
      {/* Citation verification. Off by default — adds a cheap verifier
          model call on web-search turns. See
          docs/PLAN-citation-verifiability.md. Deep Research enables it
          regardless of this toggle. */}
      <ToggleRow
        icon={ShieldCheck}
        label="Verify citations"
        description={
          verifyCitations
            ? "Web-search answers are checked against their sources"
            : "Off · enable to flag claims unsupported by their sources"
        }
        checked={verifyCitations}
        onCheckedChange={onVerifyCitations}
        ariaLabel={
          verifyCitations
            ? "Disable citation verification"
            : "Enable citation verification on web-search answers"
        }
      />
      {extraToggles}
      <div className="border-t my-1" />
      {/* Color scheme */}
      <div className="px-2 py-1">
        <p className="text-[10px] font-medium text-[var(--muted-foreground)] mb-1">Color scheme</p>
        <div className="flex gap-1">
          <button
            type="button"
            onClick={() => onColorScheme("default")}
            className={cn(
              "flex-1 h-7 rounded text-[10px] font-medium transition-colors border",
              colorScheme === "default"
                ? "bg-[var(--primary)]/15 text-[var(--primary)] border-[var(--primary)]/40"
                : "bg-transparent text-[var(--muted-foreground)] border-[var(--border)] hover:border-[var(--muted-foreground)]/40"
            )}
          >
            Default
          </button>
          <button
            type="button"
            onClick={() => onColorScheme("anthropic")}
            className={cn(
              "flex-1 h-7 rounded text-[10px] font-medium transition-colors border",
              colorScheme === "anthropic"
                ? "bg-[var(--primary)]/15 text-[var(--primary)] border-[var(--primary)]/40"
                : "bg-transparent text-[var(--muted-foreground)] border-[var(--border)] hover:border-[var(--muted-foreground)]/40"
            )}
          >
            Anthropic
          </button>
        </div>
      </div>
      {/* Theme */}
      <div className="px-2 py-1.5">
        <p className="text-[10px] font-medium text-[var(--muted-foreground)] mb-1">Theme</p>
        <div className="flex gap-1">
          {[
            { value: "light" as const, label: "Light", icon: Sun },
            { value: "dark" as const, label: "Dark", icon: Moon },
            { value: "system" as const, label: "System", icon: Monitor },
          ].map(({ value, label, icon: Icon }) => (
            <button
              key={value}
              type="button"
              onClick={() => onTheme(value)}
              className={cn(
                "flex-1 h-7 rounded text-[10px] font-medium transition-colors border inline-flex items-center justify-center gap-1",
                theme === value
                  ? "bg-[var(--primary)]/15 text-[var(--primary)] border-[var(--primary)]/40"
                  : "bg-transparent text-[var(--muted-foreground)] border-[var(--border)] hover:border-[var(--muted-foreground)]/40"
              )}
            >
              <Icon size={10} />
              {label}
            </button>
          ))}
        </div>
      </div>
      <div className="border-t my-1" />
      {/* Help */}
      <div className="px-2 py-1">
        <p className="text-[10px] font-medium text-[var(--muted-foreground)] mb-1">Help</p>
        <AccMenuShortcut keys={["⌘", "K"]} label="Command palette (or Ctrl+K)" />
        <AccMenuShortcut keys={["⏎"]} label="Send message" />
        <AccMenuShortcut keys={["⇧", "⏎"]} label="New line in input" />
        <AccMenuShortcut keys={["Esc"]} label="Close dialogs / cancel editing" />
        <div className="mt-1.5 space-y-0.5">
          {ACC_TIPS.map((t) => (
            <div key={t.title} className="text-[10px] leading-snug">
              <span className="font-medium text-[var(--foreground)]">{t.title}</span>
              <span className="text-[var(--muted-foreground)]"> — {t.detail}</span>
            </div>
          ))}
        </div>
      </div>
      <div className="border-t my-1" />
      <div className="px-2 py-1.5">
        <div className="flex items-center justify-between text-[10px] text-[var(--muted-foreground)]">
          <span>Local file cache</span>
          <span title="Approximate IndexedDB usage for this origin.">
            {usage === null ? "—" : formatFileSize(usage)}
          </span>
        </div>
        <Button
          variant="ghost"
          size="sm"
          onClick={onClearCache}
          disabled={usage === 0}
          className="w-full justify-start gap-2 mt-1 h-7 text-xs"
          title="Delete every blob stored in this browser's IndexedDB. Files that are also in Supabase Storage stay reachable; local-only files become unrecoverable."
        >
          <Trash2 size={12} />
          <span>Clear local cache</span>
        </Button>
      </div>
      <div className="border-t my-1" />
      {/* Account-level custom instructions. Local-first. */}
      <Button
        variant="ghost"
        size="sm"
        onClick={onCustomInstructions}
        className="w-full justify-start gap-2"
      >
        <Sparkles size={14} />
        <span>Custom instructions</span>
      </Button>
      {extraActions}
    </>
  )
}

const ACC_TIPS: { title: string; detail: string }[] = [
  { title: "Attach files", detail: "Click + to upload to the workspace and attach to this chat." },
  { title: "Save outputs", detail: "Hover an assistant message → archive icon saves code or markdown." },
  { title: "Bookmark a reply", detail: "Hover → bookmark icon. Bookmarks live in the Notes tab." },
  { title: "Per-workspace persona", detail: "Workspaces have a system prompt — set it on the workspaces tab." },
]

function AccMenuShortcut({ keys, label }: { keys: string[]; label: string }) {
  return (
    <div className="flex items-center justify-between gap-3 text-[10px] py-0.5">
      <span className="text-[var(--foreground)]">{label}</span>
      <span className="flex items-center gap-0.5 shrink-0">
        {keys.map((k, i) => (
          <kbd key={i} className="inline-flex items-center justify-center min-w-[1.5em] h-4 px-1 rounded border border-[var(--border)] bg-[var(--background)] text-[9px] font-mono text-[var(--foreground)]">
            {k}
          </kbd>
        ))}
      </span>
    </div>
  )
}

/**
 * Row used inside the account popover for boolean settings: a leading
 * icon, a label + small description column, and a Switch on the right.
 * Whole row is clickable as a fallback for users who don't want to aim
 * at the switch handle (clicks delegate to the same toggle).
 */
function ToggleRow({
  icon: Icon,
  label,
  description,
  checked,
  onCheckedChange,
  ariaLabel,
}: {
  icon: React.ComponentType<{ size?: number; className?: string }>
  label: string
  description: string
  checked: boolean
  onCheckedChange: (value: boolean) => void
  ariaLabel: string
}) {
  // The wrapper is a `<div>`, not a `<button>` — nesting the Switch
  // (a button) inside another button is invalid HTML and triggers a
  // hydration error. The Switch is the single focusable control per row
  // (proper `role="switch"`, keyboard support); the wrapper just adds
  // mouse convenience so users don't have to aim at the small handle.
  return (
    <div
      onClick={() => onCheckedChange(!checked)}
      role="presentation"
      className={cn(
        "w-full flex items-center gap-2 px-2 py-1.5 rounded-md text-left cursor-pointer",
        "hover:bg-[var(--accent)] transition-colors"
      )}
    >
      <Icon size={14} className="shrink-0 text-[var(--muted-foreground)]" />
      <div className="flex-1 min-w-0">
        <p className="text-xs font-medium leading-tight">{label}</p>
        <p className="text-[10px] text-[var(--muted-foreground)] leading-snug truncate">
          {description}
        </p>
      </div>
      <Switch
        checked={checked}
        onCheckedChange={onCheckedChange}
        // Stop the click from bubbling to the wrapper, otherwise the
        // wrapper's onClick would fire and re-toggle right after Switch
        // already toggled.
        onClick={(e) => e.stopPropagation()}
        aria-label={ariaLabel}
        className="shrink-0"
      />
    </div>
  )
}
