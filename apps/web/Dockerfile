# Hummingbird web app (Next) — the frontend image (wave 17,
# docs/PLAN-frontend-backend-split.md Q171).
#
# Build context is the REPO ROOT, like agent-py's: the app bundles the model
# catalog from `config/` (`@config/*`) and installs from the root bun.lock.
# `apps/web/Dockerfile.dockerignore` (beside this file) picks what is sent.
#
#   docker build -f apps/web/Dockerfile -t hummingbird/web .
#   docker build -f apps/web/Dockerfile \
#     --build-arg NEXT_PUBLIC_SUPABASE_URL=https://<project>.supabase.co \
#     --build-arg NEXT_PUBLIC_SUPABASE_ANON_KEY=<anon key> -t hummingbird/web .
#
# NEXT_PUBLIC_* are baked into the build (Next inlines them into the browser
# bundle and the server), so they are build args, not runtime env. The
# default agent-py URL `/` (same origin, behind the proxy) is what lets one
# image serve every environment. CSP_MODE is read at run time.
#
# Two stages:
#   1. `builder` installs with bun and runs `next build` with
#      NEXT_OUTPUT=standalone (next.config.ts).
#   2. `runtime` is Node with the standalone server, `.next/static` and
#      `public/` — the standalone output ships neither of the last two.

# --- Stage 1: build ---------------------------------------------------------
FROM node:24-slim AS builder

# The root package.json pins bun (packageManager); same version here.
COPY --from=oven/bun:1.3.9-slim /usr/local/bin/bun /usr/local/bin/bun

ENV NEXT_TELEMETRY_DISABLED=1

WORKDIR /app

# Manifests first, so a source change doesn't bust the install layer.
# bunfig.toml pins the hoisted layout local and CI installs use (Q151);
# without it bun 1.3 installs the workspace isolated and imports of
# hoisted transitive packages stop resolving.
COPY package.json bun.lock bunfig.toml ./
COPY apps/web/package.json apps/web/package.json
RUN --mount=type=cache,target=/root/.bun/install/cache \
    bun install --frozen-lockfile

COPY tsconfig.json ./
COPY config ./config
COPY apps/web ./apps/web

# Empty → not set at all (Next would inline an empty string otherwise).
ARG NEXT_PUBLIC_AGENT_PY_URL=/
ARG NEXT_PUBLIC_SUPABASE_URL=
ARG NEXT_PUBLIC_SUPABASE_ANON_KEY=

WORKDIR /app/apps/web
RUN set -eu; \
    [ -n "$NEXT_PUBLIC_AGENT_PY_URL" ] || unset NEXT_PUBLIC_AGENT_PY_URL; \
    [ -n "$NEXT_PUBLIC_SUPABASE_URL" ] || unset NEXT_PUBLIC_SUPABASE_URL; \
    [ -n "$NEXT_PUBLIC_SUPABASE_ANON_KEY" ] || unset NEXT_PUBLIC_SUPABASE_ANON_KEY; \
    NEXT_OUTPUT=standalone bun run build


# --- Stage 2: runtime -------------------------------------------------------
FROM node:24-slim AS runtime

ENV NODE_ENV=production \
    NEXT_TELEMETRY_DISABLED=1 \
    PORT=3000 \
    HOSTNAME=0.0.0.0 \
    CSP_MODE=report-only

WORKDIR /app

# outputFileTracingRoot is the repo root, so the server sits at
# apps/web/server.js inside the standalone tree.
COPY --from=builder --chown=node:node /app/apps/web/.next/standalone ./
COPY --from=builder --chown=node:node /app/apps/web/.next/static ./apps/web/.next/static
COPY --from=builder --chown=node:node /app/apps/web/public ./apps/web/public

# The node image's unprivileged user.
USER node
EXPOSE 3000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["node", "-e", "fetch('http://127.0.0.1:3000/sandbox/frame').then(r=>process.exit(r.ok?0:1),()=>process.exit(1))"]

CMD ["node", "apps/web/server.js"]
