"""pgvector database: хүснэгтүүд болон бичих үйлдлүүд.

documents  нэг эх файл = нэг мөр (title, tags, source_file_url)
chunks     тухайн файлын chunk бүр = нэг мөр (content, embedding)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

import psycopg


@dataclass(frozen=True)
class NewDocument:
    title: str
    tags: list[str]
    file_name: str
    source_file_url: str
    content_sha256: str
    embedding_model: str


def connect(database_url: str) -> psycopg.Connection:
    return psycopg.connect(database_url)


def migrate(conn: psycopg.Connection, embedding_dim: int) -> None:
    """Хүснэгтүүдийг үүсгэнэ. Дахин ажиллуулахад аюулгүй."""
    statements = (
        "CREATE EXTENSION IF NOT EXISTS vector",
        """
        CREATE TABLE IF NOT EXISTS documents (
            id              BIGSERIAL PRIMARY KEY,
            title           TEXT NOT NULL,
            tags            TEXT[] NOT NULL DEFAULT '{}',
            file_name       TEXT NOT NULL,
            source_file_url TEXT NOT NULL,
            content_sha256  TEXT NOT NULL UNIQUE,
            embedding_model TEXT NOT NULL,
            created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
        )
        """,
        f"""
        CREATE TABLE IF NOT EXISTS chunks (
            id          BIGSERIAL PRIMARY KEY,
            document_id BIGINT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
            chunk_index INT NOT NULL,
            content     TEXT NOT NULL,
            embedding   vector({int(embedding_dim)}) NOT NULL,
            created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
            UNIQUE (document_id, chunk_index)
        )
        """,
        # Cosine зайгаар хайх индекс: backend `embedding <=> $1`-ээр хамгийн ойр chunk-уудыг олно.
        "CREATE INDEX IF NOT EXISTS chunks_embedding_idx ON chunks USING hnsw (embedding vector_cosine_ops)",
    )
    with conn.transaction():
        for statement in statements:
            conn.execute(statement)


@dataclass(frozen=True)
class DocumentSummary:
    id: int
    title: str
    file_name: str
    tags: list[str]
    chunk_count: int
    created_at: datetime


def list_documents(conn: psycopg.Connection) -> list[DocumentSummary]:
    """Оруулсан бүх баримт, chunk-ийн тоотой нь, шинэ нь эхэндээ."""
    rows = conn.execute(
        """
        SELECT d.id, d.title, d.file_name, d.tags, count(c.id), d.created_at
        FROM documents d
        LEFT JOIN chunks c ON c.document_id = d.id
        GROUP BY d.id
        ORDER BY d.created_at DESC, d.id DESC
        """
    ).fetchall()
    return [DocumentSummary(*row) for row in rows]


def find_document(conn: psycopg.Connection, content_sha256: str) -> tuple[int, str] | None:
    """Ийм агуулгатай файл өмнө нь орсон бол (id, title)-ийг буцаана."""
    row = conn.execute("SELECT id, title FROM documents WHERE content_sha256 = %s", (content_sha256,)).fetchone()
    return (row[0], row[1]) if row else None


def delete_document(conn: psycopg.Connection, document_id: int) -> None:
    """Баримтыг устгана, chunk-ууд нь ON DELETE CASCADE-ээр хамт устна."""
    conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))


def insert_document(
    conn: psycopg.Connection,
    document: NewDocument,
    chunks: Sequence[str],
    embeddings: Sequence[Sequence[float]],
) -> int:
    """Баримт болон бүх chunk-ийг нэг transaction-д бичнэ: хагас бичигдсэн баримт үлдэхгүй."""
    if len(chunks) != len(embeddings):
        raise ValueError(f"{len(chunks)} chunk-д {len(embeddings)} embedding ирлээ")

    with conn.transaction():
        row = conn.execute(
            """
            INSERT INTO documents (title, tags, file_name, source_file_url, content_sha256, embedding_model)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                document.title,
                document.tags,
                document.file_name,
                document.source_file_url,
                document.content_sha256,
                document.embedding_model,
            ),
        ).fetchone()
        document_id = row[0]
        with conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO chunks (document_id, chunk_index, content, embedding) VALUES (%s, %s, %s, %s::vector)",
                [
                    (document_id, index, content, vector_literal(embedding))
                    for index, (content, embedding) in enumerate(zip(chunks, embeddings))
                ],
            )
    return document_id


def vector_literal(embedding: Sequence[float]) -> str:
    """pgvector-ийн текст хэлбэр: [0.1,0.2,...]"""
    return "[" + ",".join(repr(float(value)) for value in embedding) + "]"
