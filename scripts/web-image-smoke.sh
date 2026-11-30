#!/usr/bin/env bash
# The web image, run the way a deployment runs it (wave 17, Q171):
# `docker compose up proxy web agent-py` builds both images, then this
# checks, through the Caddy proxy, that
#   - `/` is served by the web container with the per-request CSP, and the
#     policy reports to agent-py on the same origin (NEXT_PUBLIC_AGENT_PY_URL
#     was baked as `/` at build time);
#   - a `/_next/static` chunk and a `public/` file are served (standalone
#     output ships neither; the Dockerfile copies them in);
#   - the sandbox frame shell keeps its own framing header;
#   - `/healthz` reaches agent-py.
#
# agent-py gets an empty env file, so a developer's keys never reach it
# (it boots without Supabase or a provider). Its own compose project and
# port, so it runs beside a dev stack. CI job `web-image`.
#
#   bash scripts/web-image-smoke.sh            # SMOKE_PORT (default 18080)
set -euo pipefail

cd "$(dirname "$0")/.."

PROJECT=hb-web-smoke
PORT="${SMOKE_PORT:-18080}"
BASE="http://localhost:${PORT}"
TMP="$(mktemp -d)"

export PROXY_PORT="$PORT"
export WEB_UPSTREAM="web:3000"
export AGENT_PY_COMPOSE_ENV_FILE="$TMP/agent-py.env"
export CSP_MODE=report-only
: >"$AGENT_PY_COMPOSE_ENV_FILE"
# Compose would read a `.env` at the repo root for ${…} values; this one
# is empty, so only the exports above count.
: >"$TMP/compose.env"

compose() { docker compose -p "$PROJECT" --env-file "$TMP/compose.env" "$@"; }

cleanup() {
  local code=$?
  if [ "$code" -ne 0 ]; then compose logs --no-color --tail 80 || true; fi
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  rm -rf "$TMP"
  exit "$code"
}
trap cleanup EXIT

fail() { echo "web-image-smoke: FAIL: $*" >&2; exit 1; }

compose up -d --build --wait proxy web agent-py

# The proxy answers as soon as Caddy is up; give the upstreams a moment.
for _ in $(seq 1 30); do
  curl -fsS -o /dev/null "$BASE/healthz" && curl -fsS -o /dev/null "$BASE/" && break
  sleep 1
done

# 1. The page, with the CSP from proxy.ts.
curl -fsS -D "$TMP/root.headers" -o "$TMP/root.html" "$BASE/" || fail "GET / did not answer 2xx"
csp="$(grep -i '^content-security-policy-report-only:' "$TMP/root.headers" || true)"
[ -n "$csp" ] || fail "GET / has no Content-Security-Policy-Report-Only header (CSP_MODE report-only)"
case "$csp" in
  *"'strict-dynamic'"*) ;;
  *) fail "the CSP has no 'strict-dynamic' (not proxy.ts's policy): $csp" ;;
esac
case "$csp" in
  *"report-uri /v1/csp-report"*) ;;
  *) fail "the CSP does not report to /v1/csp-report: NEXT_PUBLIC_AGENT_PY_URL was not baked as '/': $csp" ;;
esac
grep -qi '^x-frame-options: *DENY' "$TMP/root.headers" || fail "GET / lacks X-Frame-Options: DENY (next.config.ts headers)"

# 2. A static chunk the page references, and a public/ file.
chunk="$(grep -o '/_next/static/[^"]*\.js' "$TMP/root.html" | head -n 1 || true)"
[ -n "$chunk" ] || fail "GET / references no /_next/static chunk"
curl -fsS -o /dev/null "$BASE$chunk" || fail "GET $chunk did not answer 2xx (.next/static not in the image)"
curl -fsS -o /dev/null "$BASE/file.svg" || fail "GET /file.svg did not answer 2xx (public/ not in the image)"

# 3. The sandbox frame shell.
curl -fsS -D "$TMP/frame.headers" -o /dev/null "$BASE/sandbox/frame" || fail "GET /sandbox/frame did not answer 2xx"
grep -qi '^x-frame-options: *SAMEORIGIN' "$TMP/frame.headers" || fail "/sandbox/frame lacks X-Frame-Options: SAMEORIGIN"

# 4. agent-py through the same origin.
curl -fsS "$BASE/healthz" | grep -q '"ok"' || fail "GET /healthz did not reach agent-py"

echo "web-image-smoke: ok ($BASE: page + CSP, static chunk, public file, sandbox frame, agent-py)"
