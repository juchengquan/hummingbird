/**
 * The instructions coding agents load, checked where a mistake is silent.
 *
 * `AGENTS.md` is read at the start of every session (`CLAUDE.md` only
 * imports it); the detail is in `.claude/rules/`, each file loaded when a
 * file its `paths:` names is read. A mistyped path loads nothing, broken
 * frontmatter loads the file in every session, a rule file the map leaves
 * out is never read by another tool, and Codex stops reading `AGENTS.md`
 * after 32 KiB. None of these reports an error.
 */

import { describe, expect, test } from "bun:test"
import { execFileSync } from "node:child_process"
import { readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"

const ROOT = join(import.meta.dir, "..", "..")
const RULES_DIR = ".claude/rules"
const CODEX_READS_BYTES = 32_768

const read = (path: string) => readFileSync(join(ROOT, path), "utf8")

/** Read from disk, so a rule file not yet added to Git counts; a dotfile (macOS's .DS_Store) does not. */
const ruleFiles = readdirSync(join(ROOT, RULES_DIR))
  .filter((name) => !name.startsWith("."))
  .sort()
const trackedFiles = execFileSync("git", ["ls-files", "-z"], { cwd: ROOT, encoding: "utf8" })
  .split("\0")
  .filter(Boolean)

/**
 * The one frontmatter shape a rule file may have: `paths:`, then one quoted
 * pattern a line. Stricter than YAML, so a match is known to parse. No
 * leading `!`: a mistyped negated pattern would match almost everything.
 */
const FRONTMATTER = /^---\npaths:\n((?: {2}- "(?!!)[^"\\\n]+"\n)+)---\n\n# \S/

function pathPatterns(ruleFile: string): string[] | null {
  const list = FRONTMATTER.exec(ruleFile)?.[1]
  return list === undefined ? null : [...list.matchAll(/"([^"]+)"/g)].map((m) => m[1])
}

/** `a/{b,c}.ts` → `a/b.ts`, `a/c.ts`: a good alternative must not hide a mistyped one. */
function expandBraces(pattern: string): string[] {
  const braces = /\{([^{}]*)\}/.exec(pattern)
  if (!braces) return [pattern]
  return braces[1].split(",").flatMap((one) => expandBraces(pattern.replace(braces[0], () => one)))
}

describe("rule files", () => {
  test("there are some, all Markdown", () => {
    expect(ruleFiles.length).toBeGreaterThan(0)
    expect(ruleFiles.filter((name) => !name.endsWith(".md"))).toEqual([])
  })

  test.each(ruleFiles)("%s: `paths:` parses and every pattern matches a tracked file", (name) => {
    const patterns = pathPatterns(read(`${RULES_DIR}/${name}`))
    if (patterns === null) {
      throw new Error(`${name} must start with \`paths:\` frontmatter, one quoted pattern a line, then a # heading`)
    }
    const matchingNothing = patterns.flatMap(expandBraces).filter((pattern) => {
      const glob = new Bun.Glob(pattern)
      return !trackedFiles.some((file) => glob.match(file))
    })
    expect(matchingNothing).toEqual([])
  })
})

describe("AGENTS.md", () => {
  test("the map names exactly the rule files", () => {
    const map = /^## Map\n([\s\S]*?)^## /m.exec(read("AGENTS.md"))?.[1] ?? ""
    const named = [...map.matchAll(/^\|.*\| `([\w-]+\.md)` \|$/gm)].map((m) => m[1])
    expect(named.sort()).toEqual(ruleFiles)
  })

  test("is all that CLAUDE.md holds", () => {
    expect(read("CLAUDE.md")).toBe("@AGENTS.md\n")
  })

  test("is short enough for Codex to read whole", () => {
    expect(Buffer.byteLength(read("AGENTS.md"))).toBeLessThan(CODEX_READS_BYTES)
  })
})
