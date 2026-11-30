import path from "node:path";
import type { NextConfig } from "next";

import { refuseStaleRootEnv } from "./scripts/root-env";

// The repo root: the app lives in apps/web but bundles `config/models.json`
// from the root (`@config/*`, Q153), and Next only bundles files under its
// project root. One bun.lock sits at the root too.
const REPO_ROOT = path.join(__dirname, "..", "..");

// Next reads only apps/web's env files; a root `.env` left from before the
// split would be silently ignored, so dev / build / start stop instead (Q155).
refuseStaleRootEnv(REPO_ROOT);

const SECURITY_HEADERS: { key: string; value: string }[] = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  // Nothing in the app uses these; embedded players get no access either.
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(), payment=(), usb=(), browsing-topics=()",
  },
  // Clickjacking guard. CSP `frame-ancestors 'none'` is ignored while
  // the policy is Report-Only, so this legacy header does the enforcing
  // (no page — share links included — is meant to be embedded).
  { key: "X-Frame-Options", value: "DENY" },
  // HSTS only in production builds. Browsers ignore it on plain-http
  // responses (RFC 6797 §8.1), so `bun run start` on http://localhost is
  // unaffected; it takes effect once the deploy is served over https.
  // No `includeSubDomains`/`preload`: sibling subdomains may not be https.
  ...(process.env.NODE_ENV === "production"
    ? [{ key: "Strict-Transport-Security", value: "max-age=31536000" }]
    : []),
];

const nextConfig: NextConfig = {
  // `.next` unless overridden: the Playwright suite builds into
  // `.next-e2e` (playwright.config.ts) with its own NEXT_PUBLIC_* values,
  // so it never clobbers a normal build. tsconfig.json already lists
  // `.next-e2e/types`, so that build leaves it untouched.
  distDir: process.env.NEXT_DIST_DIR || ".next",
  // The web image (apps/web/Dockerfile, Q171) builds with
  // NEXT_OUTPUT=standalone: a self-contained server, run with Node. Local
  // builds keep the default output, so `bun run start` stays `next start`.
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  // Always defined, so the bundler inlines it and folds the e2e-only fake
  // tasks interface out of every build that doesn't set it to "1"
  // (components/agent/tasks/use-tasks-value.ts; scripts/audit-bundle.sh
  // checks). Next inlines only the NEXT_PUBLIC_* vars that are set.
  env: { NEXT_PUBLIC_E2E_TASKS_FAKE: process.env.NEXT_PUBLIC_E2E_TASKS_FAKE ?? "" },
  // The app never renders `next/image` (plain `<img>` everywhere), so the
  // `/_next/image` optimizer endpoint is dead weight. Disabling it is
  // defense-in-depth against Image Optimization advisories (SSRF, AVIF/SVG
  // RCE) — there's no reason to expose that attack surface.
  images: { unoptimized: true },
  // The browser never runs the Vercel AI Gateway provider, but `ai` (the
  // editor's chat hook) imports it at its top level, and it names the
  // gateway's key variable — which the bundle audit forbids (Q143). Browser
  // builds get a stub with the same exports (lib/client/stubs/ai-sdk-gateway.ts).
  outputFileTracingRoot: REPO_ROOT,
  turbopack: {
    root: REPO_ROOT,
    resolveAlias: {
      "@ai-sdk/gateway": { browser: "./lib/client/stubs/ai-sdk-gateway.ts" },
    },
  },
  // Allow the dev server to be hit from LAN IPs (e.g. for testing on a
  // phone on the same Wi-Fi). Without this, Next.js 16+ warns about
  // cross-origin requests to `/_next/*` and will eventually block them.
  // Add specific IPs as needed; `*` is broad but fine for dev.
  allowedDevOrigins: ["*"],
  // Static security headers for every response (pages, API, assets).
  // The per-request Content-Security-Policy (needs a nonce) is set in
  // `proxy.ts`; see docs/SECURITY.md.
  async headers() {
    return [
      {
        source: "/:path*",
        headers: SECURITY_HEADERS,
      },
      // The sandbox frame shell is framed by app pages (live artifacts,
      // MCP apps), so it can't be DENY; a later entry overrides the
      // same key. Its CSP `frame-ancestors 'self'` is the real guard —
      // see `app/sandbox/frame/route.ts`.
      {
        source: "/sandbox/frame",
        headers: [{ key: "X-Frame-Options", value: "SAMEORIGIN" }],
      },
    ];
  },
};

export default nextConfig;
