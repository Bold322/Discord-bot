"""Бүтэн урсгалыг жинхэнэ pgvector database дээр шалгана.

Зөвхөн `RUN_DB_TESTS=1` үед ажиллана. Тест бүр transaction дотор явж, төгсгөлд нь
буцаагддаг (rollback) тул database-д өгөгдөл үлдээхгүй. Embedding, bucket хоёрыг хуурамчаар орлуулна.
"""

import hashlib
import os

import pytest

from rag_worker import db
from rag_worker.config import load_settings
from rag_worker.embedder import EmbeddingError
from rag_worker.ingest import ingest_file

DIM = 1024

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="RUN_DB_TESTS=1 үед л ажиллана")


def fake_vector(text: str) -> list[float]:
    """Текст бүрт өөр чиглэлтэй нэгж вектор."""
    vector = [0.0] * DIM
    vector[int(hashlib.sha256(text.encode()).hexdigest(), 16) % DIM] = 1.0
    return vector


class FakeEmbedder:
    model = "fake-model"

    def embed(self, texts):
        return [fake_vector(text) for text in texts]


class FailingEmbedder:
    model = "fake-model"

    def embed(self, texts):
        raise EmbeddingError("API унасан")


class FakeStorage:
    def __init__(self):
        self.uploaded: dict[str, bytes] = {}

    def upload(self, key, data, file_name):
        self.uploaded[key] = data
        return f"s3://test-bucket/{key}"


@pytest.fixture
def conn():
    settings = load_settings()
    with db.connect(settings.require_database_url()) as connection:
        db.migrate(connection, DIM)
        with connection.transaction(force_rollback=True):
            yield connection


@pytest.fixture
def lesson(tmp_path):
    path = tmp_path / "хичээл-1.md"
    sentences = " ".join(f"RAG-ийн тухай өгүүлбэр дугаар {i}." for i in range(40))
    path.write_text(f"# Хичээл 1\n\n{sentences}", encoding="utf-8")
    return path


def ingest(path, conn, storage, **kwargs):
    return ingest_file(
        path, conn=conn, embedder=FakeEmbedder(), storage=storage, chunk_size=300, chunk_overlap=60, **kwargs
    )


def test_ingest_writes_document_chunks_and_source_file(conn, lesson):
    storage = FakeStorage()

    result = ingest(lesson, conn, storage, title="Хичээл 1", tags=["rag", "хичээл"])

    assert not result.skipped and result.chunk_count > 1
    assert (result.file_name, result.title) == ("хичээл-1.md", "Хичээл 1")
    title, tags, source_file_url, model = conn.execute(
        "SELECT title, tags, source_file_url, embedding_model FROM documents WHERE id = %s", (result.document_id,)
    ).fetchone()
    assert (title, tags, model) == ("Хичээл 1", ["rag", "хичээл"], "fake-model")
    key = source_file_url.removeprefix("s3://test-bucket/")
    assert key.startswith("rag/") and key.endswith("/хичээл-1.md")
    assert storage.uploaded[key] == lesson.read_bytes()

    rows = conn.execute(
        "SELECT chunk_index, content FROM chunks WHERE document_id = %s ORDER BY chunk_index", (result.document_id,)
    ).fetchall()
    assert [index for index, _ in rows] == list(range(result.chunk_count))
    assert all(len(content) <= 300 for _, content in rows)


def test_stored_embeddings_are_searchable_by_cosine_similarity(conn, lesson):
    result = ingest(lesson, conn, FakeStorage())
    target = conn.execute(
        "SELECT content FROM chunks WHERE document_id = %s AND chunk_index = 2", (result.document_id,)
    ).fetchone()[0]

    content, similarity = conn.execute(
        """
        SELECT content, 1 - (embedding <=> %(query)s::vector) AS similarity
        FROM chunks WHERE document_id = %(document_id)s
        ORDER BY embedding <=> %(query)s::vector LIMIT 1
        """,
        {"query": str(fake_vector(target)), "document_id": result.document_id},
    ).fetchone()

    assert content == target
    assert similarity == pytest.approx(1.0)


def test_same_file_is_skipped_unless_forced(conn, lesson):
    storage = FakeStorage()
    first = ingest(lesson, conn, storage)

    again = ingest(lesson, conn, storage, title="Өөр гарчиг")
    assert again.skipped and again.document_id == first.document_id
    assert again.title == first.title == "хичээл-1", "алгассан үед өмнө хадгалагдсан гарчгийг буцаана"

    forced = ingest(lesson, conn, storage, force=True)
    assert not forced.skipped and forced.document_id != first.document_id
    assert conn.execute("SELECT count(*) FROM chunks WHERE document_id = %s", (first.document_id,)).fetchone()[0] == 0
    assert conn.execute("SELECT count(*) FROM documents WHERE content_sha256 = (SELECT content_sha256 FROM documents WHERE id = %s)", (forced.document_id,)).fetchone()[0] == 1


def test_embedding_failure_writes_nothing(conn, lesson):
    storage = FakeStorage()
    before = conn.execute("SELECT count(*) FROM documents").fetchone()[0]

    with pytest.raises(EmbeddingError):
        ingest_file(lesson, conn=conn, embedder=FailingEmbedder(), storage=storage)

    assert storage.uploaded == {}
    assert conn.execute("SELECT count(*) FROM documents").fetchone()[0] == before
