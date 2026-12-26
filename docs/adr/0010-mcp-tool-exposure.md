# 0010. MCP tools disabled by default, assigned per assistant

* Status: Accepted
* Date: 2026-12-25

## Context
MCP servers can expose many tools, and some of them act on the outside world. The spec forbids
exposing every discovered tool to every assistant automatically.

## Decision
* `mcp_servers` are org-scoped (streamable HTTP). Their auth headers are Fernet-encrypted at rest,
  and their URLs pass the SSRF guard (no private, loopback, link-local or CGNAT addresses unless an
  allowlist permits them).
* Discovery (`list_tools`) upserts `tools` rows with **`enabled=false`**.
* An admin must enable a tool **and** assign it to a specific assistant. At run time a `tool_filter`
  exposes only the assigned and enabled tools.
* Tools can be marked approval-required. Every call is logged as an `agent_run_step` with sanitized
  arguments and output.
* The bundled `apps/mcp-utilities` server (time, unit conversion, safe arithmetic) is the reference
  example.

## Alternatives considered
* **Auto-enabling discovered tools**: convenient, but violates least privilege.
* **Enabling per org, available to all assistants**: still too broad for tools with side effects.

## Consequences
* Two explicit admin steps before any MCP tool can run, and integration tests verify that
  unassigned tools are never exposed.
* Schema changes on a remote server show up at the next discovery. Already-enabled tools keep their
  state.

## References

* [Model Context Protocol specification](https://modelcontextprotocol.io/specification)
* [MCP: transports (streamable HTTP)](https://modelcontextprotocol.io/specification/2025-06-18/basic/transports)
* [Agents SDK: MCP servers and tool filtering](https://openai.github.io/openai-agents-python/mcp/)
* [OWASP: SSRF prevention cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html)
* [cryptography: Fernet (secrets at rest)](https://cryptography.io/en/latest/fernet/)
