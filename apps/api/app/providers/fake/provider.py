"""Deterministic offline provider.

* Embeddings: L2-normalised hashed bag-of-words (+ bigrams) — similar texts get
  similar vectors, so semantic retrieval is meaningful in tests.
* Generation: extractive and grounded — picks the provided <source> with the
  highest lexical overlap with the question and cites it, or says it does not know.
* Structured outputs: dispatched to heuristics registered next to each schema.

Never used when an OpenAI key is configured unless AI_PROVIDER=fake.
"""

from __future__ import annotations

import hashlib
import itertools
import math
import re
from collections.abc import AsyncIterator

from app.core.tokens import count_tokens
from app.providers.base import (
    FAKE_STRUCTURED_HANDLERS,
    ChatMessage,
    EmbeddingResult,
    GenerationParams,
    GenerationResult,
    ProviderError,
    StreamEvent,
    StructuredResult,
    T,
    TokenUsage,
)

FAKE_CHAT_MODEL = "fake-chat"
FAKE_EMBED_MODEL = "fake-embedding"

STOPWORDS = frozenset(
    "a an the and or of to in on for with by is are was were be been it this that these those what which who whom "
    "how when where why do does did can could should would will shall may might must i you he she we they me my "
    "your our their its from as at about into over under than then there here not no yes if so such any all".split()
)
_WORD = re.compile(r"[a-z0-9]+")
_SOURCE = re.compile(r'<source id="(\d+)"[^>]*>(.*?)</source>', re.S)


def tokenize(text: str) -> list[str]:
    words = [w for w in _WORD.findall(text.lower()) if w not in STOPWORDS and len(w) > 1]
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words]


def fake_embed(text: str, dimensions: int) -> list[float]:
    vec = [0.0] * dimensions
    toks = tokenize(text)
    feats = toks + [f"{a}_{b}" for a, b in itertools.pairwise(toks)]
    for f in feats:
        h = hashlib.blake2b(f.encode(), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dimensions
        sign = 1.0 if h[4] & 1 else -1.0
        vec[idx] += sign * (1.0 if "_" not in f else 0.5)
    norm = math.sqrt(sum(v * v for v in vec))
    if norm == 0:
        vec[0] = 1.0
        return vec
    return [v / norm for v in vec]


def overlap(a: str, b: str) -> float:
    ta, tb = set(tokenize(a)), set(tokenize(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta)


def last_user(messages: list[ChatMessage]) -> str:
    for m in reversed(messages):
        if m.role == "user":
            return m.content
    return ""


def _question(text: str) -> str:
    m = re.search(r"<question>(.*?)</question>", text, re.S)
    return m.group(1).strip() if m else text


def grounded_answer(instructions: str, messages: list[ChatMessage]) -> str:
    blob = instructions + "\n" + "\n".join(m.content for m in messages)
    question = _question(last_user(messages))
    sources = _SOURCE.findall(blob)
    if not sources:
        return "I could not find relevant information in the available knowledge sources to answer that."
    scored = sorted(((overlap(question, body), int(sid), body) for sid, body in sources), key=lambda t: (-t[0], t[1]))
    best_score, sid, body = scored[0]
    if best_score == 0:
        return "I could not find relevant information in the available knowledge sources to answer that."
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(body.split()))
    ranked = sorted(sentences, key=lambda s: -overlap(question, s))[:2]
    ordered = [s for s in sentences if s in ranked]
    return f"{' '.join(ordered).strip()} [{sid}]"


class FakeProvider:
    name = "fake"

    def _usage(self, instructions: str, messages: list[ChatMessage], out: str) -> TokenUsage:
        return TokenUsage(
            input_tokens=count_tokens(instructions) + sum(count_tokens(m.content) for m in messages),
            output_tokens=count_tokens(out),
        )

    async def generate(
        self, *, instructions: str, messages: list[ChatMessage], params: GenerationParams
    ) -> GenerationResult:
        text = grounded_answer(instructions, messages)
        return GenerationResult(text=text, model=FAKE_CHAT_MODEL, usage=self._usage(instructions, messages, text))

    async def stream(
        self, *, instructions: str, messages: list[ChatMessage], params: GenerationParams
    ) -> AsyncIterator[StreamEvent]:
        text = grounded_answer(instructions, messages)
        for i, word in enumerate(text.split(" ")):
            yield StreamEvent(delta=word if i == 0 else " " + word)
        yield StreamEvent(done=True, usage=self._usage(instructions, messages, text), model=FAKE_CHAT_MODEL)

    async def generate_structured(
        self, *, instructions: str, messages: list[ChatMessage], schema: type[T], params: GenerationParams
    ) -> StructuredResult[T]:
        handler = FAKE_STRUCTURED_HANDLERS.get(schema)
        if handler is None:
            raise ProviderError(f"Fake provider has no structured handler for {schema.__name__}")
        raw = handler(instructions, messages)
        value = raw if isinstance(raw, schema) else schema.model_validate(raw)
        return StructuredResult(
            value=value, model=FAKE_CHAT_MODEL, usage=self._usage(instructions, messages, value.model_dump_json())
        )

    async def embed(self, texts: list[str], *, model: str, dimensions: int) -> EmbeddingResult:
        vectors = [fake_embed(t, dimensions) for t in texts]
        return EmbeddingResult(
            vectors=vectors, model=FAKE_EMBED_MODEL, usage=TokenUsage(input_tokens=sum(count_tokens(t) for t in texts))
        )
