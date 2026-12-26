# 0008. Scope of the OpenAI Agents SDK

* Status: Accepted
* Date: 2026-12-25

## Context
Agent mode needs a tool loop, guardrails, turn limits, human approval and MCP integration. Plain RAG
chat and ingestion are deterministic and gain nothing from an agent loop.

## Decision
* Use `openai-agents` **only** for assistants with `mode=agent`. Ingestion and RAG chat call
  providers directly.
* An assistant is built into one `Agent` at run time. Its tools are `function_tool`s that wrap
  platform services and receive a `TenantContext`, so **authorization is checked in code**.
* Human approval uses the SDK's `needs_approval` interruptions:
  * the `RunState` is serialized to `agent_runs.state`, with an `approval_requests` row;
  * approving or rejecting resumes the run in a worker.
* Steps, tool calls and usage are recorded through `RunHooks` (the `RunRecorder`) into
  `agent_run_steps`, `usage_records` and the run's event stream.
* Limits: `max_turns`, an overall timeout, a layered input guardrail (pattern screen plus an
  optional fast-model classifier, run before the first turn) and an output guardrail
  against prompt leakage.
* A `Model` adapter lets the fake provider drive the SDK in tests.

## Alternatives considered
* **A hand-written tool loop**: full control, but it reinvents approvals, state serialization and
  MCP.
* **LangGraph or another framework**: powerful graphs, but a heavier abstraction and less direct
  Responses API support.
* **A `TracingProcessor` for step capture**: it is global per process rather than per run, so
  attributing steps to tenants is harder. We chose `RunHooks`.

## Consequences
* One agent per assistant. Specialist handoffs (for example a compare/extract specialist) are not
  built yet; the extension point is the agent builder.
* The model classifier adds one fast-model call before each agent run. It runs blocking, not in
  parallel, so no tool can execute before the verdict: latency is traded for safety.
* SDK upgrades need the agent tests to pass, and the version is pinned.

## References

* [OpenAI Agents SDK documentation](https://openai.github.io/openai-agents-python/)
* [Agents SDK: running agents (max_turns, run results)](https://openai.github.io/openai-agents-python/running_agents/)
* [Agents SDK: tools](https://openai.github.io/openai-agents-python/tools/)
* [Agents SDK: guardrails](https://openai.github.io/openai-agents-python/guardrails/)
* [Agents SDK: human in the loop (tool approval, RunState)](https://openai.github.io/openai-agents-python/human_in_the_loop/)
* [Agents SDK: handoffs](https://openai.github.io/openai-agents-python/handoffs/)
* [Agents SDK: tracing](https://openai.github.io/openai-agents-python/tracing/)
* [Agents SDK: lifecycle hooks (RunHooks)](https://openai.github.io/openai-agents-python/ref/lifecycle/)
* [OWASP Top 10 for LLM applications: LLM01 prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
