"""The harness-trials evaluation script (`docs/PLAN-harness-trials.md`, H5, wave 7).

Drives a running agent-py over HTTP — anonymous, interactive runs on
`POST /v1/runs` — for every task x agent x model selected, answers the
pauses the task file says how to, carries multi-turn history as the
browser does, and writes a transcript per case, a summary table and the
raw JSON. Agent-agnostic: it names agents by id (`forwardedProps.agent`)
and runs whatever the target lists in `GET /v1/models`.

Not part of the agent-py service (not in the image). Modules:

* `sse` — the SSE framing of a run stream;
* `measure` — one run's stream folded; a case's measurements;
* `tasks` — the task file (`tasks.toml`) and the answers to a pause;
* `client` — the HTTP driver (start, resume, rejoin, cancel);
* `server` — a local agent-py for `--serve` / `--stub`;
* `report` — transcripts, the summary, cost from a user's price map;
* `cli` — the command line (`python -m harness_eval`).

How to run it: `services/agent-py/README.md` § Harness evaluation.
"""
