"""Worker-ийн үндсэн урсгал: файл → текст → chunk → embedding → bucket + database."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import psycopg

from rag_worker import db
from rag_worker.chunker import chunk_text
from rag_worker.extract import extract_text
from rag_worker.storage import object_key


class EmbedderLike(Protocol):
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class StorageLike(Protocol):
    def upload(self, key: str, data: bytes, file_name: str) -> str: ...


@dataclass(frozen=True)
class IngestResult:
    file_name: str
    document_id: int
    chunk_count: int
    skipped: bool  # ижил агуулгатай файл өмнө нь орсон тул дахин боловсруулаагүй


def ingest_file(
    path: Path,
    *,
    conn: psycopg.Connection,
    embedder: EmbedderLike,
    storage: StorageLike,
    title: str | None = None,
    tags: Sequence[str] = (),
    chunk_size: int = 1200,
    chunk_overlap: int = 200,
    force: bool = False,
) -> IngestResult:
    data = path.read_bytes()
    content_sha256 = hashlib.sha256(data).hexdigest()

    existing_id = db.find_document_id(conn, content_sha256)
    if existing_id is not None and not force:
        return IngestResult(path.name, existing_id, chunk_count=0, skipped=True)

    text = extract_text(data, path.name)
    chunks = [chunk.text for chunk in chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)]
    embeddings = embedder.embed(chunks)

    # Embedding амжилттай болсны дараа л гадагш бичнэ: алдаа гарвал хагас үр дүн үлдэхгүй.
    source_file_url = storage.upload(object_key(content_sha256, path.name), data, path.name)
    document = db.NewDocument(
        title=title or path.stem,
        tags=list(tags),
        file_name=path.name,
        source_file_url=source_file_url,
        content_sha256=content_sha256,
        embedding_model=embedder.model,
    )
    with conn.transaction():
        if existing_id is not None:
            db.delete_document(conn, existing_id)
        document_id = db.insert_document(conn, document, chunks, embeddings)

    return IngestResult(path.name, document_id, chunk_count=len(chunks), skipped=False)
