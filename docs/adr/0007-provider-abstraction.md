# 0007. Provider abstraction with a deterministic fake

* Status: Accepted
* Date: 2026-12-25

## Context
The platform must use OpenAI (Responses API, embeddings) in production, run its tests without
network calls or cost, run with no key in development, and keep vendor specifics out of the domain
code.

## Decision
* `app/providers/base.py` defines the `LLMProvider` protocol (`generate`, `stream`,
  `generate_structured`), `EmbeddingProvider` (`embed`) and `Reranker`.
* `OpenAIProvider` implements them on the Responses API, using `responses.parse` for structured
  output. It translates errors into platform errors without echoing secrets.
* `FakeProvider` gives deterministic hashed embeddings and template answers with citations.
* Selection: `AI_PROVIDER=auto|openai|fake`. `auto` picks `fake` when no key is set.
* Model names come only from settings: `MODEL_CHAT_DEFAULT`, `MODEL_FAST`, `MODEL_EMBEDDING` and
  `MODEL_EVAL_JUDGE`. Each assistant may pick from an allowlist.
* Every call records tokens, an estimated cost (from the pricing table) and latency in
  `usage_records`.

## Alternatives considered
* **Calling the OpenAI SDK directly in services**: less code, but tests would need HTTP mocking
  everywhere and vendors could not be swapped.
* **LiteLLM or another multi-vendor gateway**: broad coverage, but another dependency whose
  semantics trail the Responses API.

## Consequences
* The whole suite, CI, e2e and the eval gate run offline and deterministically.
* The adapter is tested on its own against a mocked HTTP transport, and real calls run only in the
  opt-in `tests/live` suite.
* Prices change, so the built-in table is a minimal estimate, overridable through `MODEL_PRICING_JSON`.
  Unpriced models are recorded with a cost of 0 and `priced=false`.

## References

* [OpenAI API reference: Responses](https://platform.openai.com/docs/api-reference/responses)
* [OpenAI: structured outputs](https://platform.openai.com/docs/guides/structured-outputs)
* [OpenAI: function calling](https://platform.openai.com/docs/guides/function-calling)
* [OpenAI: streaming responses](https://platform.openai.com/docs/guides/streaming-responses)
* [OpenAI: embeddings guide](https://platform.openai.com/docs/guides/embeddings)
* [openai-python SDK](https://github.com/openai/openai-python)
