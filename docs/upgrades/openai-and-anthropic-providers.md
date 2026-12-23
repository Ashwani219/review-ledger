# Upgrade plan: OpenAI-compatible and Anthropic providers

Status: planned, help wanted. Tracks issues #2 and #3 and the milestone "Additional providers and richer
configuration" in [docs/ROADMAP.md](../ROADMAP.md). Revised on 2026-12-22 after trying both routes against real local servers.

**The decision in short.** `provider: openai` uses the Responses API, with the transport that already exists for
Grok, and an address the user can change. That covers OpenAI, the common local servers and several hosted
services with one small adapter. The Chat Completions adapter of pull request #15 comes after it, for servers that
speak nothing else. Anthropic gets its own adapter.

## Why

review-ledger works today with two providers, Gemini and Grok, so only people with a key for one of those can try
the first half of the tool. Google's free tier is not a way out for private code: its
[terms](https://ai.google.dev/gemini-api/terms) say "Do not submit sensitive, confidential, or personal
information to the Unpaid Services". A model on the user's own computer is free, and the code stays there.

What we don't know: nobody outside the project has told us yet which server they would use. If you have one in
mind, say so on [issue #61](https://github.com/javadzareei/review-ledger/issues/61); it decides what is tested first.

## Why the Responses API first

`grok.py` already speaks the Responses API: request, streaming, retries, refusals, cut-off answers, usage. Its
class takes an `api_base` argument. Pointed at another server, without any other change, it completed plain and
streamed answers on both local servers we tried.

We ran Ollama 0.40.23 and llama.cpp (build 13209) on one computer with a tiny model of random weights. Its answers
are noise, but the protocol is real, and nothing is paid. The difference that matters for a review tool:

| What happens | Chat Completions, Ollama | Responses, Ollama | Chat Completions, llama.cpp | Responses, llama.cpp |
|---|---|---|---|---|
| The brief is longer than the model's context | **HTTP 200, most of the brief is dropped, no sign of it** | HTTP 400 with the two sizes | HTTP 400 | HTTP 400 |
| The answer reaches `max_output_tokens` | `finish_reason: length` | `status: completed`; the token count shows it | `length` | `completed`; the token count shows it |
| The answer reaches the end of the context | not reported | not reported | `length` | `completed`, not reported |

The first row decides it. Ollama's context is [4,096 tokens by default](https://docs.ollama.com/context-length) on a
computer with less than 24 GiB of video memory, and this API has
[no way to change it](https://docs.ollama.com/api/openai-compatibility). With a 4,000-line file attached, the
adapter of #15 (address changed by hand for the test) got an answer for 2,050 tokens of the brief, and `brief run`
recorded it as answered with exit code 0. Nobody would have known that the model never saw most of the file. Over
the Responses API the same brief fails with a message that says why. A cut-off *answer* is less dangerous: its
JSON record does not close, and `triage answer` and `triage scan` refuse it.

## Which service works how

"Tried" means that we ran it. "Documented" means that the service's own documentation says so and nobody has tried it
with review-ledger.

| Service | Route | Evidence |
|---|---|---|
| Gemini, Grok | their own adapters, as today | offline fixtures |
| OpenAI | Responses | [documented](https://developers.openai.com/api/reference/cli/resources/chat/index.md), recommended there for new projects |
| Ollama 0.13.3 or newer | Responses | tried, with 0.40.23 only |
| llama.cpp server | Responses | tried, with build 13209 only |
| LM Studio | Responses | [documented](https://lmstudio.ai/docs/developer/openai-compat/responses) |
| vLLM | Responses | [documented](https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/) |
| OpenRouter (one key, models of many vendors) | Responses | [documented](https://openrouter.ai/docs/api/reference/responses/overview), stateless |
| DeepSeek | Responses | [documented](https://api-docs.deepseek.com/guides/responses_api/) |
| Groq | Responses | [documented](https://console.groq.com/docs/responses-api), beta |
| Mistral | Responses | [documented](https://docs.mistral.ai/resources/release-notes/2026-11-13-responses-api-public-preview), public preview |
| Anthropic | its own adapter (step 3) | its [OpenAI-compatible layer](https://platform.claude.com/docs/en/cli-sdks-libraries/libraries/openai-sdk) has no Responses API, and Anthropic advises against it for lasting use |
| Older Ollama, and servers that speak only Chat Completions | step 2b | |

## What users get

- `provider: openai` in a brief or in `<queue>/config.json`, reading `OPENAI_API_KEY`, `OPENAI_MODEL` and an
  optional `OPENAI_BASE_URL` (default `https://api.openai.com/v1`).
- A free way to try the tool: `OPENAI_BASE_URL=http://localhost:11434/v1` and a model in Ollama, no account.
- `provider: anthropic`, reading `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL`.
- `review-ledger brief probe` works for both, like it does for Gemini and Grok.
- The same guarantees as today: recorded answers stay immutable, secrets never reach saved files, retries
  respect `Retry-After` and the run's time budget.

## Non-goals

- No third-party SDKs. Like the existing adapters, use `urllib.request` from the standard library only
  (see CONTRIBUTING.md, rule 1).
- No tool use, file upload or multi-turn conversations. A brief is one stateless request.
- No live API calls in tests.
- No list of services in the code. One address variable covers them; the table above lives in the docs.

## How the provider layer works today

Read these before writing code:

- `review_ledger/providers/base.py`: the `Provider` protocol (`name`, `api_key_env`, `default_model_env`,
  `terms_url`, `send()`, `probe()`), the result types `ProviderResult` and `ProbeResult`, and
  `call_with_retry()`, which handles retries, `Retry-After` and the run deadline. New adapters must use it.
- `review_ledger/providers/grok.py`: the Responses API transport. It is organised as module-level functions
  (`build_request`, `call`, `call_stream`, `merge_chunks`, `extract_usage`, `render`, `_probe_call`) plus a
  `GrokProvider` class that ties them together.
- `review_ledger/providers/__init__.py`: the `PROVIDERS` registry used by `get_provider()`.
- Five places outside `providers/` know Gemini and Grok by name: three in `review_ledger/brief.py`
  (`_safe_response()`, `_publish_attempt()` and `clean_error_chunks()` in `run_answer()`) and two in
  `review_ledger/_security.py` (the provider names an attachment policy may use, and the key variables whose values
  are redacted).

## Step-by-step

### Step 1: one registry (small, do this first)

1. Add `transport_module(name)` to `review_ledger/providers/__init__.py`. It returns the module of a registered
   provider.
2. Use it in the three places in `brief.py`. For an unknown name in `_publish_attempt()`, raise `BriefError`
   instead of silently using the Grok module.
3. In `_security.py`, take the allowed policy names and the key variables from `PROVIDERS`. Until then, a policy
   with `"provider": "openai"` is refused.
4. Test it with a fake third provider.

This step changes nothing for Gemini and Grok, and it makes the other steps independent of each other.

### Step 2a: `provider: openai` on the Responses API

A subclass of the Grok provider with another address, key variable and model variable was 30 lines in a trial, and
`brief run` and `brief probe` then worked with Ollama from start to end. What it needs beyond that:

1. **Address.** `OPENAI_BASE_URL` comes from the environment, never from a brief, because the key is sent there.
   Accept `https://`, and `http://` only for `localhost`, `127.0.0.1` and `[::1]`. Refuse anything else with
   `BriefError`. Do not follow redirects: `urllib` would send the `Authorization` header on to the new address.
2. **Key.** Local servers need none. When the address is on this computer and `OPENAI_API_KEY` is not set, send the
   request without a real key instead of stopping with "OPENAI_API_KEY is not set".
3. **Model names.** Allow `/` and `:`, as in `vendor/model` and `qwen3:8b`. The Grok check refuses both.
4. **Cut-off answers.** Ollama and llama.cpp say `completed` when the answer hit `max_output_tokens`. When
   `output_tokens` is at least the limit that was sent, set `completion` to `truncated`.
5. **Origin.** "openai" no longer says who answered. Write the server's address into the answer's header. The input
   fingerprint already changes with `api_base`.
6. **Thinking.** Map `thinking` to `reasoning.effort` as for Grok, plus `minimal` and `max`. Models accept
   different values, and some servers ignore the field, so the header says what was asked, not what was done.
7. **Tools.** Refuse `code_execution`, `search` and `url_context` at first. OpenAI's code interpreter needs an
   extra [container setting](https://developers.openai.com/api/docs/guides/tools-code-interpreter), and local
   servers have none of them. `probe` then sends only the plain request.
8. **Terms.** Set `terms_url` to OpenAI's official terms, and say in the module docstring that other servers have
   their own terms, which the user must follow.

Tests (`tests/test_openai.py`), all offline with a fake `urlopen`: a complete, a truncated (by status and by token
count) and a refused answer; a 400 for a brief that is too long; a 429 with `Retry-After`; a 401 that is not
retried; a stream cut in the middle; addresses that are refused; a redirect; a local address without a key; a key
that appears in a response.

**Checking a real server without paying.** Before the pull request is merged, run one brief that fits and one that is
too long against a local Ollama, and paste the output. Any small model will do, since only the protocol is checked.

### Step 2b: Chat Completions, for servers that speak nothing else

Pull request #15 is the start of this, and it stays useful: some servers will not get the Responses API. It should
be built when somebody names a server that needs it. Two things we learned for it:

- **Never record an answer to a brief that was cut.** Ollama does this silently on this API. Compare
  `usage.prompt_tokens` with the size of what was sent, or refuse Ollama here and point to step 2a.
- **The length limit has two names.** OpenAI's reference calls `max_tokens` deprecated and
  [not compatible with its o-series models](https://developers.openai.com/api/reference/cli/resources/chat/index.md)
  in favour of `max_completion_tokens`; the documentation of Ollama and OpenRouter lists `max_tokens`. Ollama 0.40.23
  and llama.cpp accepted both. Send the new name, and retry once with the old one when the server rejects it.

It also needs `finish_reason` mapped (`stop` to `complete`, `length` to `truncated`, `content_filter` to `refused`,
anything else to `failed`), an `error` object inside a HTTP 200 answer treated as an error, the shared
`call_with_retry()`, and a name of its own such as `openai-chat`.

### Step 3: Anthropic adapter (`review_ledger/providers/anthropic.py`)

1. **Endpoint:** `POST https://api.anthropic.com/v1/messages`, headers `x-api-key: <key>`,
   `anthropic-version` (a fixed, documented value) and `content-type: application/json`.
2. **Request:** top-level `system` string, one `user` message, and `max_tokens`, which this API requires and which
   includes the thinking. Map `thinking` to `thinking: {"type": "adaptive"}` with `output_config.effort`; the token
   budgets of older models are refused by the current ones. Do not send `temperature` unless the brief sets it: the
   current models refuse it, and that should be a clear error, not a dropped setting.
3. **Streaming:** the API sends server-sent events (`message_start`, `content_block_start`,
   `content_block_delta`, `message_delta`, `message_stop`, `error`). Store each event as a chunk, merge them
   in `merge_chunks()`, and keep partial chunks when the stream breaks.
4. **Rendering:** render text blocks as the answer. Thinking blocks come back empty unless the request asks for
   `"display": "summarized"`; render the summary under a `## Reasoning summary` heading, as the Grok adapter does.
   Never render signature or redacted-thinking payloads (they stay in the JSON record only).
5. **Completion state:** `stop_reason` `end_turn` or `stop_sequence` to `complete`, `max_tokens` to
   `truncated`, `refusal` to `refused`, otherwise `failed`.
6. **Errors and retries:** 429 and 529 (overloaded) carry `Retry-After`; treat 529 like 503. Add 529 to the
   retried statuses only for this adapter, or map it to 503 before raising, so the shared constants stay
   unchanged.
7. **Probe:** `GET https://api.anthropic.com/v1/models`, then the standard probe prompt.
8. **Terms:** cite Anthropic's official commercial terms URL in `terms_url` and the module docstring.
9. **Register** `"anthropic"` in `PROVIDERS`. After step 1 nothing else needs its name.

Tests mirror step 2a, with SSE fixtures for a full stream, a stream cut after a few deltas, an `error` event,
and a 529 followed by success.

### Step 4: documentation

1. Add both providers to the **Providers** table in `README.md`, with endpoint, key variable, model variable
   and terms link, and a short note on what was verified.
2. Add an example for a local server, with the one setting everybody will need: a larger context, for example
   `OLLAMA_CONTEXT_LENGTH=32768 ollama serve`.
3. Move the items in `docs/ROADMAP.md` and `ROADMAP.md` from planned to done.

## How to split the work

Each of these can be its own pull request, and different people can take them:

| Part | Depends on | Size |
|---|---|---|
| Step 1, one registry | nothing | small |
| Step 2a, `openai` on the Responses API | step 1 | small to medium |
| Step 2b, Chat Completions (from #15) | step 1, and somebody who needs it | medium |
| Step 3, Anthropic adapter | step 1 | medium |
| Step 4, docs | with 2a and 3 | small |

The author of #15 has the first choice of step 2a until 5 January 2027. For everything else, comment on
[issue #61](https://github.com/javadzareei/review-ledger/issues/61) before you start, so two people don't build the
same thing.

## Done when

- `provider: openai` and `provider: anthropic` work in `brief run` and `brief probe` with offline tests
  covering complete, truncated, refused, failed, retried and interrupted answers.
- A brief that is longer than a local model's context fails with a clear message and is never recorded as answered.
- `ruff check .` and `python -m pytest -q` pass with no new runtime dependency.
- Nothing outside `review_ledger/providers/` knows a provider by name.
- README lists both providers with their terms links.

## Risks and how to handle them

- **APIs change.** Keep the request minimal, and pin the `anthropic-version` header to a documented value.
- **Compatible servers differ.** Some ignore a setting, some refuse it. Say in the answer metadata what was asked
  for. Do not quietly drop `store: false`: it is there for privacy.
- **An answer can still end early without a sign** when it reaches the end of a local model's context (last row of
  the first table). The JSON record then does not close, and `triage` refuses it.
- **Secrets.** Never log headers. Follow the existing redaction tests.
