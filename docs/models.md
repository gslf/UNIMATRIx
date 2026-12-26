# Model configuration

For a local comparison of two GGUF files, use the [offline runner](benchmarking.md#local-gguf-comparisons).
It launches llama.cpp directly and requires no API credentials or model configuration files.

For dashboard runs and HTTP endpoints, create a JSON file in `config/models/` using
**Model settings**. The engine requests one decision per simulated week. Keep credentials
in a separate file or an environment variable. The dashboard writes `*-credentials.json`
with mode `0600` on POSIX and a protected user-only ACL on Windows. The permissions apply
before the key is written and survive atomic replacement. See the Windows
[CreateFileW security attributes](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)
and the [limits of chmod on Windows](https://docs.python.org/3/library/os.html#os.chmod).

## Model cards and settings

The model card travels with a run. Published fields can include the parameter counts, architecture,
quantization, context, temperature, output mode, seed and output budget. The dashboard and Explorer
can infer a size from an explicit size token such as `-8B` in a name. An asterisk marks estimates.
Enter the actual counts in model settings to override them. The viewer needs no model registry.

```json
{
  "model": "qwen3-27b",
  "snapshot": "qwen3-27b-q4_k_m@2026-09",
  "endpoint": "http://127.0.0.1:1234",
  "context_tokens": 16384,
  "budget_track": "accounted_compute",
  "temperature": 0.2,
  "structured_output": "decision_schema"
}
```

| Field | Meaning |
| --- | --- |
| `model`, `snapshot`, `endpoint` | Required. `snapshot` names an immutable build of the weights; it is recorded with every run. |
| `parameters_b`, `active_parameters_b` | Optional positive parameter counts in billions. The active count requires a total and cannot exceed it. |
| `architecture`, `quantization` | Optional labels such as `MoE` and `Q4_K_M`. Use consistent spelling for comparisons. |
| `budget_track` | Required. `accounted_compute` refuses providers that do not report generated tokens; `opaque_compute` accepts them. |
| `context_tokens` | LM Studio only (`http://host:port`): the SDK loads or verifies the model with this context and refuses a mismatch instead of truncating. |
| `context_bytes_verified` | Any OpenAI-compatible endpoint without `context_tokens`: the verified prompt capacity in UTF-8 bytes, at least 24,000. The minimum alone is insufficient for a full v4 episode. |
| `managed_instance` | LM Studio: load a dedicated instance for the run and unload only that instance afterwards. |
| `max_input_tokens`, `max_output_tokens` | Optional budgets; an over-long prompt stops before generation. |
| `temperature`, `top_p`, `top_k`, `seed`, penalties | Sampling. Unset controls keep provider defaults; temperature defaults to 0. For OpenAI-compatible APIs, explicit `temperature: null` omits it (blank in the editor). |
| `reasoning_effort` | `low`, `medium` or `high`, verified against the model's advertised capabilities (LM Studio). |
| `reasoning_delimiters` | Two tags (e.g. `["<think>", "</think>"]`) that split inline reasoning from the answer; requires `constrain_output: false`. |
| `structured_output` | `json_object` (default) or `decision_schema`: the provider constrains the answer to the steward's JSON schema. |
| `constrain_output` | `false` sends no response format at all, for providers that reject it. |
| `system_prompt`, `personality`, `persona` | Optional personality appended to the steward's static instructions (presets: `GET /api/personalities`). |
| `api_key_env` or `api_key_file` | Credentials from an environment variable or a separate file, never inline. |
| `request_timeout_seconds` | Whole-decision deadline (default 28,800 s = 8 h); a timeout is a non-retryable infrastructure failure. |
| `model_sha256`, `backend_revision`, prices | Provenance and cost metadata, recorded with the run. |
| `openrouter` | OpenRouter-only routing and reasoning options, forwarded as `provider` and `reasoning` in the request. See below. |

Unknown fields are rejected. Provider errors include the response details with credentials
redacted. HTTP 429 and 503 receive up to six retries, with increasing waits from 15 seconds to
5 minutes plus jitter, respecting `Retry-After` (seconds or an HTTP date). Retries stop when the
next wait would exceed a 15-minute elapsed budget; a longer server delay is reported instead
of retrying early. Known credit/quota exhaustion errors are not retried. Health checks report
errors immediately. Other transient failures retain the runner's three-attempt limit. A run
that still fails is marked *failed* with the error, and its decision log lets it resume from
the last recorded week. Successful calls record HTTP retry count and wait time.

## OpenRouter

Use `endpoint: "https://openrouter.ai/api"` and the **OpenAI-compatible API** backend.
The transport appends `/v1/chat/completions`; do not include `/v1` in the configured endpoint.
Use `context_bytes_verified` for HTTP endpoints. On [v4](recipes/v4.md) the engine
checks system and user content before every call. Allow space separately for the chat
template, schema and output. A byte count cannot establish the tokenizer's actual limit.
With `context_tokens`, LM Studio counts the templated input on v4 and reserves 32 tokens
plus the configured output limit (one token minimum if unspecified). An overrun interrupts
the run. Inspect the reference path offline with `unimatrix context-check --recipe hell-v4`.

Add the API key in the model
editor and save; credentials remain separate from the configuration and reports.

To pin an endpoint and enable thinking, add this configuration (provider slugs come from
OpenRouter's public model endpoints API):

```json
{
  "openrouter": {
    "provider": {
      "only": ["deepinfra/fp8"],
      "allow_fallbacks": false,
      "require_parameters": true,
      "quantizations": ["fp8"]
    },
    "reasoning": {"enabled": true, "exclude": false, "effort": "high"}
  }
}
```

The editor preserves these options when adding a key or changing other fields, and displays
the chosen provider and reasoning status. `only` restricts routing; an unavailable provider
fails instead of silently selecting another. The optional `quantizations` filter affects routing;
the top-level `quantization` field is descriptive only. For providers whose precision is unknown,
omit the filter and record `quantization: "unknown"` rather than claiming BF16.

For a price ceiling add `"max_price": {"prompt": 0.1, "completion": 0.4, "request": 0}`
inside `openrouter.provider`. OpenRouter filters eligible routes by USD per million prompt
and output tokens and by USD per request. See [provider pricing filters](https://openrouter.ai/docs/guides/routing/provider-selection#maximum-price).
This only limits unit prices. For a spending limit across a study, use a dedicated capped key
and account for all simultaneous requests, retries and tests. The final API charge for a
completed request is available in [usage.cost](https://openrouter.ai/docs/cookbook/administration/usage-accounting).

`reasoning.enabled: true` requests thinking. `effort` is optional and must be supported by the
selected model/provider; omitting it keeps the provider default. `reasoning.exclude: false`
keeps available reasoning in the response. For example, the Anthropic Haiku endpoint does not
accept temperature: use `temperature: null` instead of asking OpenRouter to silently ignore it.
This is different from the LM Studio-only top-level `reasoning_effort` field.

Use `budget_track: "accounted_compute"`. The output cap includes reasoning as well as the final
answer on most providers; 65,536 tokens leaves margin over the recorded Flash runs. The
connection test for explicitly enabled OpenRouter reasoning allows up to 8,192 tokens (or the
configured output cap, if smaller) and 120 seconds. It reports output exhaustion separately
from a malformed JSON response. Health checks are paid inference requests too.

Logs record the requested routing/reasoning, returned provider name, request ID, and provider
usage (including reported cost). The snapshot field records the observed catalog version;
it does not pin an upstream checkpoint. Prices in configurations are estimates, may include
promotions, and do not override the provider's billing.

References: [provider routing](https://openrouter.ai/docs/guides/routing/provider-selection),
[reasoning](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens).

## Parallel seeds

Use `--parallelism N` or **Parallel seeds** in the dashboard to play several villages
concurrently. Each village keeps its own history. LM Studio shares the loaded weights,
while active requests still need space for their context and generated tokens.

- With `managed_instance`, the engine loads one dedicated instance on the first decision
  and unloads it when the run ends, pauses or fails.
- Otherwise the engine uses the existing model instance or lets LM Studio load it.
  The first lookup or request is serialized to avoid duplicate loads.

Check **Max Concurrent Predictions** in the model's load settings. For a shared KV cache,
size the context for the longest simultaneous prompts and replies. The growing v4 archive
can make late weeks much larger than the first week. Start with one seed at a time if
memory is limited. If a seed fails, the remaining seeds stop and the run can be resumed.

Run a health check and record the runtime before a long study.

```bash
uv run unimatrix doctor --model config/models/my-model.json --output /tmp/model-health.json
```

It exits with status 1 when the model does not answer with a JSON object.

## GPT response formats

For GPT‑4.1 mini on OpenRouter, select **Decision schema**, enable constraints and use
the identifier `openai/gpt-4.1-mini`. The HTTP adapter for GPT names (except GPT‑OSS and
managed context sessions) sends strict, closed objects with a separate shape for each
of the 14 actions. Optional speech, merchant bids and unanswered probabilities can be null.
Only active forecast IDs appear. The workshop field changes with the weekly task.
This follows the [OpenAI Structured Outputs schema requirements](https://platform.openai.com/docs/guides/structured-outputs)
and [OpenRouter structured output format](https://openrouter.ai/docs/guides/features/structured-outputs).

**JSON object** and the connection check request generic JSON on GPT. They do not test
the decision grammar. Disabling constraints omits the response format. The adapter
does not silently retry with a different grammar on provider rejection. Individual
decisions record the requested format and schema digest when using HTTP. GPT‑OSS
and local constrained decoders keep the flexible action grammar. Exact compatibility
still depends on the selected model, provider and endpoint.
