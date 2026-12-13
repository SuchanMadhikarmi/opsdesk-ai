import asyncio
from pathlib import Path

import pytest

import opsdesk.retrieval as retrieval
from opsdesk.config import RUNBOOKS_DIR
from opsdesk.retrieval import RunbookChunk, chunk_runbook, format_excerpts


def test_chunking_splits_sections() -> None:
    chunks = chunk_runbook(RUNBOOKS_DIR / "payments-500.md")
    headings = {chunk.heading for chunk in chunks}
    assert {"Symptoms", "Likely causes", "Checks", "Recommended actions"} <= headings
    assert all(chunk.text.strip() for chunk in chunks)
    assert all(chunk.path.name == "payments-500.md" for chunk in chunks)


def test_format_excerpts_includes_filename_and_heading() -> None:
    chunk = RunbookChunk(Path("/tmp/password-reset-email.md"), "Reset", "Symptoms", "Emails never arrive.")
    text = format_excerpts([chunk])
    assert "password-reset-email.md" in text
    assert "Symptoms" in text
    assert "Emails never arrive." in text


def test_no_chunks_returns_message() -> None:
    assert format_excerpts([]) == "(no relevant runbooks found)"


def test_keyword_fallback_selects_relevant(monkeypatch) -> None:
    async def boom(texts):
        raise RuntimeError("ollama offline")

    monkeypatch.setattr(retrieval, "_embed_cached", boom)
    result = asyncio.run(retrieval.retrieve_runbooks("checkout returns 500 for EU users"))
    assert result.method == "keyword"
    assert result.weak is False
    assert result.chunks[0].path.name == "payments-500.md"


def test_keyword_fallback_marks_weak(monkeypatch) -> None:
    async def boom(texts):
        raise RuntimeError("ollama offline")

    monkeypatch.setattr(retrieval, "_embed_cached", boom)
    result = asyncio.run(retrieval.retrieve_runbooks("quantum banana helicopter"))
    assert result.method == "keyword"
    assert result.weak is True


def _fake_chunks() -> list[RunbookChunk]:
    return [
        RunbookChunk(Path("/tmp/a.md"), "A", "Symptoms", "alpha alpha alpha"),
        RunbookChunk(Path("/tmp/b.md"), "B", "Symptoms", "beta beta beta"),
    ]


def test_embedding_retrieval_selects_by_similarity(monkeypatch) -> None:
    monkeypatch.setattr(retrieval, "all_chunks", _fake_chunks)

    async def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(retrieval, "_embed_cached", fake_embed)
    result = asyncio.run(retrieval.retrieve_runbooks("anything"))
    assert result.method == "embedding"
    assert result.weak is False
    assert pytest.approx(result.chunks[0].score) == 1.0


def test_embedding_retrieval_marks_weak_below_threshold(monkeypatch) -> None:
    monkeypatch.setattr(retrieval, "all_chunks", _fake_chunks)

    async def fake_embed(texts):
        return [[0.0, 1.0] for _ in texts[:-1]] + [[1.0, 0.0]]

    monkeypatch.setattr(retrieval, "_embed_cached", fake_embed)
    result = asyncio.run(retrieval.retrieve_runbooks("anything"))
    assert result.method == "embedding"
    assert result.weak is True
    assert result.chunks  # best-effort chunk is still returned for diagnostics
