import asyncio
import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import (
    EMBED_TIMEOUT_SECONDS,
    EMBEDDINGS_CACHE,
    MIN_KEYWORD_SCORE,
    MIN_RETRIEVAL_SCORE,
    OLLAMA_EMBED_MODEL,
    RUNBOOKS_DIR,
)
from .llm import client as openai_client

logger = logging.getLogger("opsdesk.retrieval")

_STOPWORDS = {
    "the", "a", "an", "and", "or", "for", "to", "of", "in", "on", "with", "is",
    "are", "be", "this", "that", "it", "we", "our", "users", "user", "when",
    "not", "no", "may", "can", "after", "some", "all",
}

# Small process-level cache so repeated triages don't re-read the JSON file.
_embedding_cache: dict[str, list[float]] | None = None


@dataclass
class RunbookChunk:
    path: Path
    doc_title: str
    heading: str
    text: str
    score: float = 0.0


@dataclass
class RetrievalResult:
    chunks: list[RunbookChunk]
    method: str
    weak: bool
    best_score: float = 0.0
    names: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.names = [chunk.path.name for chunk in self.chunks]


def _terms(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS and len(t) > 2}


def chunk_runbook(path: Path) -> list[RunbookChunk]:
    """Split one runbook into section-level chunks (## headings keep their context)."""
    lines = path.read_text().splitlines()
    doc_title = path.stem
    heading = "Overview"
    body: list[str] = []
    chunks: list[RunbookChunk] = []

    def flush() -> None:
        text = "\n".join(body).strip()
        if text:
            chunks.append(RunbookChunk(path=path, doc_title=doc_title, heading=heading, text=text))

    for line in lines:
        if line.startswith("# "):
            doc_title = line[2:].strip() or doc_title
        elif line.startswith("## "):
            flush()
            body = []
            heading = line[3:].strip() or heading
        else:
            body.append(line)
    flush()
    return [chunk for chunk in chunks if not (chunk.heading == "Overview" and len(chunk.text) < 40)]


def all_chunks() -> list[RunbookChunk]:
    chunks: list[RunbookChunk] = []
    for path in sorted(RUNBOOKS_DIR.glob("*.md")):
        chunks.extend(chunk_runbook(path))
    return chunks


def _embed_input(chunk: RunbookChunk) -> str:
    return f"{chunk.doc_title} — {chunk.heading}\n{chunk.text}"


def format_excerpts(chunks: list[RunbookChunk]) -> str:
    if not chunks:
        return "(no relevant runbooks found)"
    return "\n\n".join(f"### FILE: {chunk.path.name} — {chunk.heading}\n{chunk.text}" for chunk in chunks)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def _cache_key(text: str) -> str:
    return hashlib.sha256(f"{OLLAMA_EMBED_MODEL}\x00{text}".encode()).hexdigest()


def _load_cache() -> dict[str, list[float]]:
    global _embedding_cache
    if _embedding_cache is not None:
        return _embedding_cache
    try:
        _embedding_cache = json.loads(EMBEDDINGS_CACHE.read_text())
    except (OSError, ValueError):
        _embedding_cache = {}
    return _embedding_cache


def _save_cache(cache: dict[str, list[float]]) -> None:
    try:
        EMBEDDINGS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        EMBEDDINGS_CACHE.write_text(json.dumps(cache))
    except OSError:
        pass


async def _embed_texts(texts: list[str]) -> list[list[float]]:
    response = await openai_client.embeddings.create(model=OLLAMA_EMBED_MODEL, input=texts)
    return [item.embedding for item in response.data]


async def _embed_cached(texts: list[str]) -> list[list[float]]:
    cache = _load_cache()
    missing = [text for text in texts if _cache_key(text) not in cache]
    if missing:
        vectors = await _embed_texts(missing)
        for text, vector in zip(missing, vectors):
            cache[_cache_key(text)] = vector
        _save_cache(cache)
    return [cache[_cache_key(text)] for text in texts]


def _keyword_retrieve(query: str, chunks: list[RunbookChunk], k: int) -> RetrievalResult:
    query_terms = _terms(query)
    scored = []
    for chunk in chunks:
        score = float(len(query_terms & _terms(_embed_input(chunk))))
        scored.append(RunbookChunk(chunk.path, chunk.doc_title, chunk.heading, chunk.text, score))
    scored.sort(key=lambda chunk: chunk.score, reverse=True)
    best = scored[0].score if scored else 0.0
    strong = [chunk for chunk in scored if chunk.score >= MIN_KEYWORD_SCORE][:k]
    if strong:
        return RetrievalResult(strong, "keyword", False, best)
    return RetrievalResult(scored[: min(k, max(1, len(scored)))], "keyword", True, best)


async def retrieve_runbooks(query: str, k: int = 3) -> RetrievalResult:
    """Section-level retrieval: embedding similarity with a deterministic keyword fallback.

    `weak=True` means nothing cleared the relevance threshold; callers should treat the
    evidence as unreliable and require human investigation instead of approving.
    """
    chunks = all_chunks()
    if not chunks:
        return RetrievalResult([], "none", True, 0.0)

    try:
        vectors = await asyncio.wait_for(
            _embed_cached([_embed_input(chunk) for chunk in chunks] + [query]),
            timeout=EMBED_TIMEOUT_SECONDS,
        )
    except Exception as exc:  # noqa: BLE001 - Ollama may be offline, slow, or missing the embed model
        logger.warning("embedding retrieval unavailable (%s); using keyword fallback", exc)
        return _keyword_retrieve(query, chunks, k)

    query_vector = vectors[-1]
    scored = [
        RunbookChunk(chunk.path, chunk.doc_title, chunk.heading, chunk.text, _cosine(query_vector, vector))
        for chunk, vector in zip(chunks, vectors[:-1])
    ]
    scored.sort(key=lambda chunk: chunk.score, reverse=True)
    best = scored[0].score if scored else 0.0
    strong = [chunk for chunk in scored if chunk.score >= MIN_RETRIEVAL_SCORE][:k]
    if strong:
        return RetrievalResult(strong, "embedding", False, best)
    return RetrievalResult(scored[: min(k, max(1, len(scored)))], "embedding", True, best)
