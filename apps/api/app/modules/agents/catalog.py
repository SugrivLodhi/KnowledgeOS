"""Catalog of built-in platform tools (metadata only; no SDK imports).

Assistants reference built-in tools by name. Implementations live in
``app.modules.agents.builtin_tools`` and always enforce authorization in code.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BuiltinTool:
    name: str
    title: str
    description: str
    requires_approval: bool = False
    requires_memory: bool = False


BUILTIN_TOOLS: dict[str, BuiltinTool] = {
    t.name: t
    for t in [
        BuiltinTool(
            "knowledge_search",
            "Knowledge search",
            "Hybrid semantic + keyword search over the assistant's knowledge bases, returning cited passages.",
        ),
        BuiltinTool(
            "search_documents", "Document search", "Find documents by title or tag in the assistant's knowledge bases."
        ),
        BuiltinTool(
            "summarize_document", "Summarize document", "Produce a concise summary of one document the user can access."
        ),
        BuiltinTool(
            "compare_documents",
            "Compare documents",
            "Compare two accessible documents and report similarities and differences.",
        ),
        BuiltinTool(
            "extract_structured_data",
            "Structured extraction",
            "Extract fields defined by a JSON Schema from an accessible document.",
        ),
        BuiltinTool(
            "remember",
            "Remember",
            "Save a long-term note about the user (only when memory is enabled).",
            requires_memory=True,
        ),
    ]
}
