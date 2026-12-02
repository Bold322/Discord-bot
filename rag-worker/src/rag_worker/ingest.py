"""Worker-ийн үндсэн урсгал: файл → текст → chunk → embedding → bucket + database."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePath
from typing import Protocol

import psycopg

from rag_worker import db
from rag_worker.chunker import chunk_text
from rag_worker.config import Settings
from rag_worker.embedder import Embedder
from rag_worker.extract import extract_text
from rag_worker.storage import Storage, object_key


class EmbedderLike(Protocol):
    model: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class StorageLike(Protocol):
    def upload(self, key: str, data: bytes, file_name: str) -> str: ...


@dataclass(frozen=True)
class IngestResult:
    file_name: str
    title: str
    document_id: int
    chunk_count: int
    skipped: bool  # ижил агуулгатай файл өмнө нь орсон тул дахин боловсруулаагүй


def ingest_file(path: Path, **options) -> IngestResult:
    """Диск дээрх файлыг оруулна. Сонголтууд нь `ingest_bytes`-ийнхтэй ижил."""
    return ingest_bytes(path.read_bytes(), path.name, **options)


def ingest_bytes(
    data: bytes,
    file_name: str,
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
    file_name = PurePath(file_name).name  # гаднаас ирсэн нэрэнд хавтасны зам байж болно
    content_sha256 = hashlib.sha256(data).hexdigest()

    existing = db.find_document(conn, content_sha256)
    if existing is not None and not force:
        existing_id, existing_title = existing
        return IngestResult(file_name, existing_title, existing_id, chunk_count=0, skipped=True)

    text = extract_text(data, file_name)
    chunks = [chunk.text for chunk in chunk_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)]
    embeddings = embedder.embed(chunks)

    # Embedding амжилттай болсны дараа л гадагш бичнэ: алдаа гарвал хагас үр дүн үлдэхгүй.
    source_file_url = storage.upload(object_key(content_sha256, file_name), data, file_name)
    document = db.NewDocument(
        title=title or PurePath(file_name).stem,
        tags=list(tags),
        file_name=file_name,
        source_file_url=source_file_url,
        content_sha256=content_sha256,
        embedding_model=embedder.model,
    )
    with conn.transaction():
        if existing is not None:
            db.delete_document(conn, existing[0])
        document_id = db.insert_document(conn, document, chunks, embeddings)

    return IngestResult(file_name, document.title, document_id, chunk_count=len(chunks), skipped=False)


def build_ingestor(settings: Settings) -> Callable[[bytes, str, str | None], IngestResult]:
    """Жинхэнэ DeepInfra, bucket, pgvector-тэй холбогдсон `(data, file_name, title) → IngestResult` функц.

    Тохиргоо дутуу бол ConfigError.
    """
    database_url = settings.require_database_url()
    storage = Storage(settings.require_bucket())
    embedder = Embedder(
        settings.require_deepinfra_api_key(),
        model=settings.embedding_model,
        dim=settings.embedding_dim,
        batch_size=settings.embedding_batch_size,
    )

    def ingest(data: bytes, file_name: str, title: str | None = None) -> IngestResult:
        with db.connect(database_url) as conn:
            return ingest_bytes(
                data,
                file_name,
                conn=conn,
                embedder=embedder,
                storage=storage,
                title=title,
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )

    return ingest
