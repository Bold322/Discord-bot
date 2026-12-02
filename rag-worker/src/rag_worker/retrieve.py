"""Асуултын embedding-тэй хамгийн төстэй chunk-уудыг pgvector-оос хайна."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from rag_worker.db import vector_literal


@dataclass(frozen=True)
class RetrievedChunk:
    title: str
    file_name: str
    chunk_index: int
    content: str
    similarity: float  # cosine similarity: 1 = яг ижил утга, 0 = хамааралгүй


def search(
    conn: psycopg.Connection,
    embedding: Sequence[float],
    *,
    threshold: float,
    top_k: int,
) -> list[RetrievedChunk]:
    """Similarity нь threshold-оос багагүй chunk-уудаас хамгийн төстэй top_k-г буцаана."""
    rows = conn.execute(
        """
        SELECT d.title, d.file_name, c.chunk_index, c.content,
               1 - (c.embedding <=> %(query)s::vector) AS similarity
        FROM chunks c
        JOIN documents d ON d.id = c.document_id
        WHERE 1 - (c.embedding <=> %(query)s::vector) >= %(threshold)s
        ORDER BY c.embedding <=> %(query)s::vector
        LIMIT %(top_k)s
        """,
        {"query": vector_literal(embedding), "threshold": threshold, "top_k": top_k},
    ).fetchall()
    return [RetrievedChunk(*row) for row in rows]
