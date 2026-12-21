# Upgrade plan: OpenAI-compatible and Anthropic providers

Status: planned, help wanted. Tracks issues #2 and #3 and the 0.3.0 milestone in
[docs/ROADMAP.md](../ROADMAP.md). Open pull request #15 already implements a first OpenAI-compatible adapter;
read it before you start.

## Why

review-ledger works today with two providers, Gemini and Grok. Most people who want two models to review
their code already pay for OpenAI or Anthropic, or run a local model. Adding these providers is the biggest
single step toward people being able to try the tool.

An OpenAI-compatible adapter also covers any server that speaks the same Chat Completions API: local servers
such as Ollama, llama.cpp's server and vLLM, and hosted routers. That gives people a free way to try the tool.

## What users get

- `provider: openai` in a brief or in `<queue>/config.json`, reading `OPENAI_API_KEY`, `OPENAI_MODEL` and an
  optional `OPENAI_BASE_URL` (default `https://api.openai.com/v1`).
- `provider: anthropic`, reading `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL`.
- `review-ledger brief probe` works for both, like it does for Gemini and Grok.
- The same guarantees as today: recorded answers stay immutable, secrets never reach saved files, retries
  respect `Retry-After` and the run's time budget.

## Non-goals

- No third-party SDKs. Like the existing adapters, use `urllib.request` from the standard library only
  (see CONTRIBUTING.md, rule 1).
- No tool use, file upload or multi-turn conversations. A brief is one stateless request.
- No live API calls in tests.

## How the provider layer works today

Read these before writing code:

- `review_ledger/providers/base.py`: the `Provider` protocol (`name`, `api_key_env`, `default_model_env`,
  `terms_url`, `send()`, `probe()`), the result types `ProviderResult` and `ProbeResult`, and
  `call_with_retry()`, which handles retries, `Retry-After` and the run deadline. New adapters must use it.
- `review_ledger/providers/grok.py`: the closest model to follow. It is organised as module-level functions
  (`build_request`, `call`, `call_stream`, `merge_chunks`, `extract_usage`, `render`, `_probe_call`) plus a
  `GrokProvider` class that ties them together.
- `review_ledger/providers/__init__.py`: the `PROVIDERS` registry used by `get_provider()`.
- `review_ledger/brief.py`: two places pick a transport module by name with a hard-coded mapping,
  `{"gemini": gemini, "grok": grok}` in `_safe_response()` and `gemini if ... else grok` in
  `_publish_attempt()`. A third provider must not fall through to the Grok module there.

## Step-by-step

### Step 1: let brief.py find any provider's transport module (small, do this first)

1. In `review_ledger/providers/__init__.py`, add a function `transport_module(name: str) -> ModuleType`
   that returns the module for a registered provider (for example by giving each provider class a
   `transport` attribute that points to its module, or by keeping a second dict next to `PROVIDERS`).
2. Replace both hard-coded mappings in `brief.py` with that function. For an unknown name in
   `_publish_attempt()`, raise `BriefError` instead of silently using the Grok module.
3. Add a test in `tests/test_brief.py` that registers a fake provider with its own `merge_chunks()` and
   `render()`, publishes an attempt, and checks that the fake module was used.

This step changes no behaviour for Gemini and Grok, and it makes steps 2 and 3 independent of each other.

### Step 2: OpenAI-compatible adapter (`review_ledger/providers/openai_compat.py`)

Start from pull request #15. Its CI currently fails on `ruff check`, so first bring it up to date with `main`
and fix the lint errors, then fill in what it lacks against this list.

1. **Endpoint:** `POST {base}/chat/completions`, with `Authorization: Bearer <key>`. Default base
   `https://api.openai.com/v1`; `OPENAI_BASE_URL` overrides it. Accept only `https://` base URLs, plus
   `http://localhost`, `http://127.0.0.1` and `http://[::1]` for local servers. Refuse anything else with
   `BriefError`.
2. **Request:** `messages` with the brief's system prompt as the `system` message and the prompt plus
   attachments as one `user` message. Map `temperature` directly. Map `thinking` to `reasoning_effort` only
   when the model accepts it; if the server rejects the field, record that in
   `ProviderResult.thinking_config_dropped` the way the Gemini adapter does.
3. **Response:** non-streamed by default (one chunk, like Grok's default). Optional streaming with
   `"stream": true` and `"stream_options": {"include_usage": true}`, read with `response_lines()` from
   `base.py`, keeping partial chunks on a mid-stream error (`ApiError.partial`).
4. **Completion state:** map `finish_reason` to `ProviderResult.completion`: `stop` to `complete`,
   `length` to `truncated`, `content_filter` to `refused`, anything else or missing to `failed`.
5. **Usage:** copy `prompt_tokens`, `completion_tokens` and `total_tokens` into `usage`. Do not estimate cost.
6. **Errors:** reuse the pattern of `grok.http_error()`: parse the JSON error message, read `Retry-After`
   (seconds or HTTP date), and raise `ApiError(status, message, retry_after)` so `call_with_retry()` can
   retry 429 and 5xx.
7. **Probe:** `GET {base}/models`, then send the standard probe prompt (see `has_probe_answer()` in
   `base.py`) to at most a few text models, skipping names that look like embedding, audio or image models
   (reuse the idea of `_NON_TEXT_MODEL_RE` in `grok.py`).
8. **Terms:** set `terms_url` to OpenAI's official API terms page and say in the module docstring that other
   compatible servers have their own terms, which the user must follow.
9. **Register** `"openai": OpenAICompatProvider` in `PROVIDERS` and its transport module from step 1.

Tests (`tests/test_openai_compat.py`), all offline with a fake `urlopen`:

- A complete answer, a truncated one (`finish_reason: "length"`), a refusal, and an empty `choices` list.
- A 429 with `Retry-After`, then success, checking the wait passed to the fake `sleep`.
- A 401 that is not retried.
- A stream cut in the middle, checking that the partial chunks are kept.
- A base URL that is not allowed (`http://example.com`).
- An API key that appears in a response is redacted in saved files (follow `tests/test_secret_redaction.py`).
- `probe` against a fake model list.

### Step 3: Anthropic adapter (`review_ledger/providers/anthropic.py`)

1. **Endpoint:** `POST https://api.anthropic.com/v1/messages`, headers `x-api-key: <key>`,
   `anthropic-version` (a fixed, documented value) and `content-type: application/json`.
2. **Request:** top-level `system` string, one `user` message, `max_tokens` (required by this API; add a
   documented default and a brief/config key if you need it), `temperature`. Map `thinking` to the API's
   extended-thinking setting with a token budget, and record a drop in `thinking_config_dropped` if the
   model refuses it.
3. **Streaming:** the API sends server-sent events (`message_start`, `content_block_start`,
   `content_block_delta`, `message_delta`, `message_stop`, `error`). Store each event as a chunk, merge them
   in `merge_chunks()`, and keep partial chunks when the stream breaks.
4. **Rendering:** render text blocks as the answer. Render thinking blocks under a `## Reasoning summary`
   heading, as the Grok adapter does, and never render signature or redacted-thinking payloads (they stay in
   the JSON record only).
5. **Completion state:** `stop_reason` `end_turn` or `stop_sequence` to `complete`, `max_tokens` to
   `truncated`, `refusal` to `refused`, otherwise `failed`.
6. **Errors and retries:** 429 and 529 (overloaded) carry `Retry-After`; treat 529 like 503. Add 529 to the
   retried statuses only for this adapter, or map it to 503 before raising, so the shared constants stay
   unchanged.
7. **Probe:** `GET https://api.anthropic.com/v1/models`, then the standard probe prompt.
8. **Terms:** cite Anthropic's official commercial terms URL in `terms_url` and the module docstring.
9. **Register** `"anthropic"` in `PROVIDERS` and its transport module.

Tests mirror step 2, with SSE fixtures for a full stream, a stream cut after a few deltas, an `error` event,
and a 529 followed by success.

### Step 4: documentation

1. Add both providers to the **Providers** table in `README.md`, with endpoint, key variable, model variable
   and terms link, and a short note on what was verified (offline fixtures only, unless someone ran a live
   test and says so in the pull request).
2. Add an `OPENAI_BASE_URL` example for a local server (Ollama listens on `http://localhost:11434/v1`).
3. Move the items in `docs/ROADMAP.md` and `ROADMAP.md` from planned to done.

## How to split the work

Each of these can be its own pull request, and different people can take them:

| Part | Depends on | Size |
|---|---|---|
| Step 1, transport lookup in brief.py | nothing | small |
| Step 2, OpenAI-compatible adapter (finish #15) | step 1 | medium |
| Step 3, Anthropic adapter | step 1 | medium |
| Step 4, docs | steps 2 and 3 | small |

Comment on the tracking issue before you start a part, so two people don't build the same thing.

## Done when

- `provider: openai` and `provider: anthropic` work in `brief send` and `brief probe` with offline tests
  covering complete, truncated, refused, failed, retried and interrupted answers.
- `ruff check .` and `python -m pytest -q` pass with no new runtime dependency.
- No hard-coded provider-to-module mapping remains in `brief.py`.
- README lists both providers with their terms links.

## Risks and how to handle them

- **APIs change.** Keep the request minimal, and pin the `anthropic-version` header to a documented value.
- **Compatible servers differ.** Some ignore `reasoning_effort` or `stream_options`. Treat unknown fields
  being rejected as a dropped setting, not a failure, and say so in the answer metadata.
- **Secrets.** Never log headers. Follow the existing redaction tests.
