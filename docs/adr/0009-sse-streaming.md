# 0009. SSE with resumable Redis streams

* Status: Accepted
* Date: 2026-12-25

## Context
Chat answers and agent runs stream tokens, tool calls, approvals and citations. Agent runs execute
in workers, not in the request that watches them, and a browser may disconnect and come back.

## Decision
* Server-Sent Events (`sse-starlette`) with typed events: `retrieval`, `delta`, `tool_call`,
  `approval_required`, `citation`, `usage`, `done` and `error`.
* Agent-run events are written to a Redis stream per run. Each SSE event carries the stream id as
  its `id`, and clients resume with `?after=<id>`.
* Chat streams straight from the request, with a 15 s keep-alive ping and `X-Accel-Buffering: no`.
  Caddy uses `flush_interval -1`.

## Alternatives considered
* **WebSockets**: bidirectional, but needs a different auth path and more proxy configuration, and
  the traffic here only flows from server to client.
* **Polling**: simple, but high latency and wasteful.

## Consequences
* Works through ordinary HTTP proxies and the Next.js rewrite. The client parses with `fetch`
  streaming, so Authorization headers can be sent, which `EventSource` cannot do.
* Run streams outlive the request, so a page reload or a worker handover does not lose events.

## References

* [WHATWG HTML standard: server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
* [MDN: server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events)
* [sse-starlette](https://github.com/sysid/sse-starlette)
* [OpenAI: streaming responses](https://platform.openai.com/docs/guides/streaming-responses)
