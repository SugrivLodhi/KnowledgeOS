"""Prometheus metrics (exposed at /metrics)."""

from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter("kos_http_requests_total", "HTTP requests", ["method", "route", "status"])
HTTP_LATENCY = Histogram("kos_http_request_seconds", "HTTP request latency", ["method", "route"])
LLM_CALLS = Counter("kos_llm_calls_total", "Model calls", ["operation", "model", "success"])
LLM_LATENCY = Histogram(
    "kos_llm_call_seconds", "Model call latency", ["operation"], buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64)
)
LLM_TOKENS = Counter("kos_llm_tokens_total", "Tokens consumed", ["operation", "direction"])
RETRIEVAL_LATENCY = Histogram("kos_retrieval_seconds", "Retrieval latency", ["mode"])
INGESTION_JOBS = Counter("kos_ingestion_jobs_total", "Ingestion job outcomes", ["status"])
AGENT_RUNS = Counter("kos_agent_runs_total", "Agent run outcomes", ["status"])
TOOL_CALLS = Counter("kos_tool_calls_total", "Agent tool calls", ["tool", "status"])
