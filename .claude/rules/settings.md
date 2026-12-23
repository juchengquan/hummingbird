---
paths:
  - "apps/web/.env.example"
  - "services/agent-py/.env.example"
  - "apps/web/next.config.ts"
  - "apps/web/proxy.ts"
  - "apps/web/app/layout.tsx"
  - "apps/web/app/sandbox/**"
  - "apps/web/lib/server/**"
  - "apps/web/lib/shared/sandbox-frame.ts"
  - "apps/web/components/live-artifact/**"
  - "apps/web/scripts/check-next-env.ts"
  - "services/agent-py/src/agent_py/settings.py"
  - "scripts/env-split.ts"
  - "config/**"
  - "docker-compose.yml"
  - "docs/SECURITY.md"
---

# Environment Variables

Each app has its own env file (wave 14, Q154):

- `apps/web/.env` (or `.env.local`; example `apps/web/.env.example`) —
  only `NEXT_PUBLIC_*` and `CSP_MODE`. Beyond these the Next app reads
  `NODE_ENV` and two build settings, which are not set here: the e2e
  setups set `NEXT_DIST_DIR`, and the web Dockerfile sets `NEXT_OUTPUT`.
  A check fails the build on any other `process.env` read (it also allows
  `NEXT_RUNTIME`), and `bun run audit:bundle` greps the bundle for every
  server secret's name (Q143).
- `services/agent-py/.env` (example `services/agent-py/.env.example`) —
  every server secret and setting; full table in
  `services/agent-py/README.md` § Configuration. agent-py finds it from
  its own package, whatever the start directory; `AGENT_PY_ENV_FILE`
  names another file, and empty reads none (agent-py's test suite and
  both e2e stacks set it empty so a developer's keys never reach them).

A value both halves need is set in each (`NEXT_PUBLIC_SUPABASE_URL` /
`SUPABASE_URL`). A repo-root `.env` / `.env.local` is read by neither:
both apps refuse to start while one exists (Q155), and `bun run
env:split` writes the two files from it (refuses to overwrite, prints key
names only) — then remove the root file.

**The frontend (Next):**

- **agent-py URL** (`NEXT_PUBLIC_AGENT_PY_URL`) — where the browser
  reaches agent-py (`/` behind the same-origin proxy; README "Same-origin
  backend"). A deploy without it still builds, but the app (share pages
  too) shows a full-page "This deploy has no backend configured" screen
  pointing at the setup docs (Q137).
- **Supabase** (`NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`)
  — optional. Enables password sign-in and cloud sync of workspaces,
  conversations, files, and conversation assets. Without it the app runs
  anonymously on `localStorage` only; the auth UI is hidden. The session
  stays in `@supabase/ssr`'s cookie storage in the browser (Q144).
- **Content-Security-Policy** (`CSP_MODE`) — optional, `report-only`
  (default) | `enforce` | `off`; unset/unknown → `report-only`.
  `proxy.ts` (Next 16's renamed middleware) mints a per-request nonce,
  puts the policy on the request (Next reads the nonce from it and stamps
  its own scripts; `app/layout.tsx` reads `x-nonce` for the inline theme
  script — so every page renders dynamically, and Next stays a server,
  Q128) and on the response. The policy is a pure builder in
  `lib/server/security/csp.ts` (nonce + `'strict-dynamic'` scripts,
  `'unsafe-inline'` styles, the Supabase (https only — nothing subscribes
  to Realtime) and `NEXT_PUBLIC_AGENT_PY_URL` origins in `connect-src`). Reports go to agent-py's `POST /v1/csp-report`
  (logged as one `{"evt":"csp_violation",…}` line each); with no agent-py
  URL the policy carries no `report-uri` (Q140). Static headers (nosniff,
  Referrer-Policy, Permissions-Policy, X-Frame-Options, production HSTS)
  live in `next.config.ts` `headers()`. A new third-party origin the
  browser talks to must be added to the builder. Live-artifact and
  MCP-app iframes never use `srcdoc` (it would inherit the app policy and
  block their scripts under `enforce`): they load the static shell `GET
  /sandbox/frame` (`app/sandbox/frame/route.ts`, excluded from the proxy
  matcher) with `sandbox="allow-scripts"` and post the HTML in
  (`components/live-artifact/sandboxed-frame.tsx`, protocol in
  `lib/shared/sandbox-frame.ts`); the shell sends its own always-enforced
  CSP from `lib/server/security/sandbox-frame.ts` (inline + pinned CDNs,
  `connect-src 'none'`, `frame-ancestors 'self'`). `lib/server` is just
  these two modules now. See `docs/SECURITY.md` for reading reports and
  when to flip to `enforce`.

**agent-py** (details and defaults: `services/agent-py/README.md`
§ Configuration):

- **Model providers** — `ANTHROPIC_API_KEY` (+ `ANTHROPIC_BASE_URL`),
  `AI_GATEWAY_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY` (DeepSeek's
  Anthropic-format endpoint, routed before the Gateway for `deepseek/*`),
  `MINIMAX_CN_API_KEY` + `MINIMAX_CN_BASE_URL` (M3.1 Flash and M3 only;
  also `generateImage`), `OLLAMA_BASE_URL` (+
  `OLLAMA_API_KEY`; the `ollama` provider's `allowInsecureBaseUrl` lets a
  loopback / private host through — only for endpoints you control). Each
  catalog model (`config/models.json`) is served by the first configured
  provider in its `routes` (`config/providers.json`); `GET /v1/models`
  lists what runs. With no provider configured there is no mock answer:
  the picker and the chat say so plainly, pointing at the setup docs
  (Q131).
- **Supabase (server side)** — `SUPABASE_JWT_SECRET` or a JWKS URL
  (verifies the browser's access token), `SUPABASE_DB_URL` (the direct
  connection: worker, scheduler, reconciler, runs), `SUPABASE_URL`.
- **Require sign-in for AI** (`REQUIRE_AUTH_FOR_AI`) — optional, default
  off. `true`/`1` refuses anonymous runs and anonymous calls to the
  signed-out endpoints with `401 { code: "auth_required" }`; `/v1/extract`
  is served without its vision pass. Strict values; anything else fails
  closed. The client maps `auth_required` — and any 401 to a call it
  sent without a token (agent-py answers those `401 auth`, Q142) — to a
  "Sign in required" bubble / toast with a Sign in action
  (`lib/client/auth/auth-required.ts`).
- **Trusted proxy hops** (`TRUSTED_PROXY_HOPS`, default `1`;
  `CLIENT_IP_HEADER`) — how agent-py takes the client IP for its per-IP
  limits: the `X-Forwarded-For` entry that many places from the right
  (left entries are client-spoofable), or a single-value header a trusted
  edge overwrites. **A reverse proxy in front of agent-py is required for
  per-IP limits.** See `docs/SECURITY.md`.
- **MCP** — `MCP_ENCRYPTION_KEY` (cloud-mode MCP credentials;
  `openssl rand -base64 32`; never persisted; rotating it invalidates
  stored credentials) and `MCP_ALLOW_PRIVATE_HOSTS` (default off; only
  the exact value `true` lets MCP traffic reach loopback / RFC 1918 /
  `.local` hosts — a dev MCP server — re-checked at connect time;
  link-local and cloud-metadata stay blocked; any value other than
  `true` / `false` / empty stops the service at boot). Never enable it on
  a shared deployment.
- **Code interpreter** (`CODE_SANDBOX_BASE_URL` and `CODE_SANDBOX_*` caps)
  — `runCode` in a local **microsandbox** microVM (airgapped; the
  `sandbox` extra), registered only where a startup check passes;
  absent → no `runCode` (no mock). `services/agent-py/README.md` § Code
  interpreter; `docs/PLAN-execution-sandbox.md`.
- **Vision document extraction** (`VISION_MODEL`) — the catalog model
  `/v1/extract`'s best-effort PDF vision pass uses (must be flagged
  `supportsVision` and served); unset → the first such model; none → no
  vision pass.
- **Worker / scheduler / reconciler** — `WORKER_DRY_RUN`,
  `SCHEDULER_ENABLED`, `RUNS_RECONCILE_*`, `TASK_NO_WORKER_TIMEOUT_MINUTES`
  (`agent-service.md`).
- **Agents** (`RUNS_AGENTS`, default `native`; the former id `standard`
  is accepted as its alias, with a startup warning) — the agents
  (harnesses) the deploy offers a chat run, comma-separated; served only
  when also implemented (`deep` / `claude-sdk` need their extras,
  `stub-alt` stub-only; `runs-and-agents.md` → Agents).
