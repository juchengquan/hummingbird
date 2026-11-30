"""FastAPI routers split per domain.

`main.py:create_app()` calls `app.include_router(<module>.router)` for
each. Each router owns its endpoints + the pydantic models on the
request/response shape + any private helper functions used only by
that domain.

Shared dependencies (settings, JWT auth, DB pool, structlog logger)
flow through `Depends()` rather than closures so each router is
independently importable and unit-testable.

"Ported from `app/api/…`" (or `lib/server/…`) names the Next code a
router was first written against. That code was removed in wave 13 of
`docs/PLAN-frontend-backend-split.md` (it is in git history); the
contract (`packages/contract/openapi.yaml`) is what a router answers to.
"""

from . import extract, health, images, mcp, summarize, url, whoami

__all__ = [
    "extract",
    "health",
    "images",
    "mcp",
    "summarize",
    "url",
    "whoami",
]
