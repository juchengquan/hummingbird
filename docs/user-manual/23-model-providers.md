<!-- related: config/providers.json, config/models.json, services/agent-py/src/agent_py/model_routes.py, services/agent-py/src/agent_py/tools/minimax_image_client.py -->

# Model providers

## What it is
Hummingbird talks to model providers through `config/providers.json`
and `config/models.json`. The first declares how to talk to each
provider; the second declares which models exist and how to route
them.

## Supported providers

| Provider | Type | Auth |
|---|---|---|
| `deepseek` (Anthropic-compatible, `https://api.deepseek.com/anthropic`) | `anthropic` | `DEEPSEEK_API_KEY` |
| `gateway` (Vercel AI Gateway) | `gateway` | `AI_GATEWAY_API_KEY` |
| `minimax-cn` (Anthropic-compatible) | `anthropic` | `MINIMAX_CN_BASE_URL` + `MINIMAX_CN_API_KEY` |
| `ollama` (local) | `openai` | Optional `OLLAMA_API_KEY`; `allowInsecureBaseUrl: true` |
| `openrouter` | `openai` | `OPENROUTER_API_KEY` |

## Adding a model

Two files, one PR:

1. **Provider entry** in `config/providers.json` if it's a new
   provider. Existing providers already there.
2. **Model entry** in `config/models.json`. Each model has an id
   (e.g. `openrouter/anthropic/claude-sonnet-4.5`), a list of
   `routes` (one or more `{via, ...}` entries that pick the
   provider), and optionally a `fallbacks` array of upstream ids
   the provider should try in order.

## Per-route fallback list

For OpenRouter models, declare a `fallbacks: [...]` array of
upstream model ids in `config/models.json`. The dispatcher injects
this as `body.models` on every OpenRouter request, so when the
primary upstream is overloaded or errored, OpenRouter tries the
fallbacks in order without re-sending.

## Tips & gotchas
- Only enable the Ollama provider for endpoints you control. By
  setting `OLLAMA_BASE_URL` you accept that the URL is trusted
  not to exfiltrate any header the AI SDK may attach.
- The `minimax-cn` provider requires BOTH
  `MINIMAX_CN_BASE_URL` AND `MINIMAX_CN_API_KEY` to activate.
  Either var unset -> falls through to the gateway. It serves only
  MiniMax M3.1 Flash and M3; MiniMax M2.7 runs on the gateway only.
- The `deepseek` provider is tried first for the `deepseek/*` models
  (`deepseek/deepseek-v4-flash` -> `deepseek-flash`,
  `deepseek/deepseek-v4-pro` -> `deepseek-v4-pro`), the gateway after
  it. Only DeepSeek v4 Flash takes images; DeepSeek v4 Pro replaces an
  image with "[Unsupported Image]".
- `openrouter/auto` lets OpenRouter pick the upstream per request
  based on prompt length, latency budget, and price. Use it for
  one-id-fits-all setups.
- The agent service (agent-py) reads the same provider variables, plus
  `ANTHROPIC_API_KEY` for `anthropic/*` models directly
  (`services/agent-py/README.md` § Models and providers). With none of
  them set it serves no model, and on the agent-py backends the app says
  **"No model provider is configured on this deploy"** in the model
  picker and the chat and won't send — set at least one and restart
  agent-py.

## Related
- [Environment variables](21-environment-variables.md)
- [Architecture overview](27-architecture-overview.md)
