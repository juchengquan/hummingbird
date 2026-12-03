"""Start a local agent-py for an evaluation (`--serve` / `--stub`).

`uvicorn agent_py.main:app` from this checkout, on a free loopback port,
with this interpreter (the agent-py venv `uv run` gives it) — never
`docker compose`, whose project the owner's hosted stack uses.

* **real** (`--serve`): agent-py reads its own `.env` as usual
  (`services/agent-py/.env`, or `--env-file` → `AGENT_PY_ENV_FILE`), and
  the process environment adds only the evaluation's settings: the agents
  to offer, the rate-limit key on the socket peer, and limits sized for one
  client running cases back to back (the anonymous start limits, the
  per-IP web-tool window), so no case is refused or loses a tool call to
  a limit meant for the public.
* **stub** (`--stub`, the tests): no env file at all, the model-free stub
  harness (`RUNS_STUB_HARNESS=true`; `deep` runs its real graph over an
  in-process fake model), a dummy Anthropic key on a closed port so the
  catalog's `anthropic/*` models are listed, every other provider off.
  Spends nothing.
"""

from __future__ import annotations

import contextlib
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator, Mapping
from pathlib import Path

import httpx

__all__ = [
    "AGENT_PY_DIR",
    "EVAL_LIMITS",
    "STUB_ENV",
    "env_file_keys",
    "local_agent_py",
    "real_env",
]

AGENT_PY_DIR = Path(__file__).resolve().parents[1]

EVAL_LIMITS: dict[str, str] = {
    "TRUSTED_PROXY_HOPS": "0",
    "CLIENT_IP_HEADER": "",
    "RUNS_RATE_PER_MINUTE": "1000",
    "RUNS_ANONYMOUS_RATE_PER_MINUTE": "1000",
    "RUNS_ANONYMOUS_DAILY_BUDGET": "100000",
    "RUNS_ANONYMOUS_MAX_CONCURRENT": "50",
    "WEB_TOOL_RATE_LIMIT_PER_MINUTE": "1000",
}

STUB_ENV: dict[str, str] = {
    "AGENT_PY_ENV_FILE": "",
    "RUNS_STUB_HARNESS": "true",
    "RUNS_AGENTS": "standard,deep,stub-alt",
    "SUPABASE_URL": "",
    "SUPABASE_JWT_SECRET": "",
    "SUPABASE_DB_URL": "",
    "REQUIRE_AUTH_FOR_AI": "",
    "ANTHROPIC_API_KEY": "eval-stub-not-a-key",
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",
    "AI_GATEWAY_API_KEY": "",
    "OPENROUTER_API_KEY": "",
    "MINIMAX_CN_BASE_URL": "",
    "MINIMAX_CN_API_KEY": "",
    "DEEPSEEK_API_KEY": "",
    "OLLAMA_BASE_URL": "",
    "OLLAMA_API_KEY": "",
    "TAVILY_API_KEY": "",
    "CODE_SANDBOX_BASE_URL": "",
    **EVAL_LIMITS,
}


def real_env(*, agents: str, env_file: Path | None) -> dict[str, str]:
    """`--serve`'s overrides on top of agent-py's own `.env`."""
    env = {**EVAL_LIMITS, "RUNS_AGENTS": agents, "RUNS_STUB_HARNESS": "false"}
    if env_file is not None:
        env["AGENT_PY_ENV_FILE"] = str(env_file)
    return env


def env_file_keys(path: Path | None) -> set[str]:
    """The names of the variables a `.env` file sets to a non-empty value.
    Values are looked at only to tell empty from set, never kept or shown."""
    if path is None or not path.is_file():
        return set()
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, rest = line.partition("=")
        name = name.removeprefix("export ").strip()
        if rest.strip().strip("'\"").strip():
            keys.add(name)
    return keys


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@contextlib.contextmanager
def local_agent_py(
    env: Mapping[str, str], *, log_path: Path, startup_timeout_s: float = 120.0
) -> Iterator[str]:
    """Run agent-py until the block exits; yields its base URL. Its output
    goes to `log_path` (it can hold request lines, never a key)."""
    port = _free_port()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    child_env = {**os.environ, **env}
    with log_path.open("wb") as log:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "agent_py.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=AGENT_PY_DIR,
            env=child_env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        url = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + startup_timeout_s
            while True:
                if proc.poll() is not None:
                    raise RuntimeError(
                        f"agent-py exited ({proc.returncode}) while starting; see {log_path}"
                    )
                try:
                    if httpx.get(f"{url}/healthz", timeout=2.0).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError(f"agent-py did not start in time; see {log_path}")
                time.sleep(0.25)
            yield url
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
