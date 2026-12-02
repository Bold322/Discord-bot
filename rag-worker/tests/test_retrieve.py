"""Хайлтыг жинхэнэ pgvector дээр шалгана. `RUN_DB_TESTS=1` үед л ажиллана, төгсгөлд нь rollback хийнэ."""

import math
import os

import pytest

from rag_worker import db
from rag_worker.config import load_settings
from rag_worker.retrieve import search

DIM = 1024

pytestmark = pytest.mark.skipif(os.environ.get("RUN_DB_TESTS") != "1", reason="RUN_DB_TESTS=1 үед л ажиллана")


def vector(similarity: float) -> list[float]:
    """Асуултын вектортой (эхний тэнхлэг) яг `similarity` cosine similarity-тай нэгж вектор."""
    return [similarity, math.sqrt(1 - similarity**2)] + [0.0] * (DIM - 2)


QUESTION = vector(1.0)


@pytest.fixture
def conn():
    with db.connect(load_settings().require_database_url()) as connection:
        db.migrate(connection, DIM)
        with connection.transaction(force_rollback=True):
            # Database-д байгаа жинхэнэ баримтууд үр дүнд орохгүй: жинхэнэ embedding-ийн нэг тэнхлэг дээрх
            # утга 0.1-ээс бага байдаг тул эхний тэнхлэгийн дагуух асуулттай 0.5-аас дээш төстэй гарахгүй.
            document = db.NewDocument("Тест баримт", ["тест"], "test.md", "s3://b/rag/x/test.md", "sha-test", "fake")
            db.insert_document(
                connection,
                document,
                ["маш төстэй", "дунд зэрэг", "бага зэрэг", "хамааралгүй"],
                [vector(0.9), vector(0.7), vector(0.55), vector(0.2)],
            )
            yield connection


def test_returns_chunks_above_threshold_most_similar_first(conn):
    chunks = search(conn, QUESTION, threshold=0.5, top_k=10)

    assert [c.content for c in chunks] == ["маш төстэй", "дунд зэрэг", "бага зэрэг"]
    assert [c.similarity for c in chunks] == pytest.approx([0.9, 0.7, 0.55], abs=1e-4)
    assert (chunks[0].title, chunks[0].file_name, chunks[0].chunk_index) == ("Тест баримт", "test.md", 0)


def test_top_k_limits_the_number_of_chunks(conn):
    assert [c.content for c in search(conn, QUESTION, threshold=0.5, top_k=2)] == ["маш төстэй", "дунд зэрэг"]


def test_nothing_is_returned_when_no_chunk_reaches_the_threshold(conn):
    assert search(conn, QUESTION, threshold=0.95, top_k=5) == []
