"""Файлыг төслийн ingestion замаар (extract_text → chunk_text → embed) локал BGE-M3 ONNX-оор боловсруулна.

Анхдагчаар database-д бичихгүй: chunk текст, metadata, векторыг JSON болгон --out руу хадгална.
--db-url, --schema өгвөл төслийн `ingest_bytes`-ийг зөвхөн localhost дээрх тусгай schema-д ажиллуулна.
Файлыг bucket руу upload хийхгүй (source_file_url = local://...). DeepInfra, OpenAI дуудахгүй.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path, PurePath
from time import perf_counter
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bge_m3_local import LocalBgeM3Embedder  # noqa: E402

from rag_worker.chunker import chunk_text  # noqa: E402
from rag_worker.extract import extract_text  # noqa: E402

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class LocalOnlyStorage:
    """Bucket-ийн оронд: файлыг хаашаа ч илгээхгүй, зөвхөн тэмдэглэгээний URL буцаана."""

    def upload(self, key: str, data: bytes, file_name: str) -> str:
        return f"local://{key}"


def dry_run(path: Path, embedder: LocalBgeM3Embedder, out: Path, chunk_size: int, overlap: int) -> None:
    data = path.read_bytes()
    t = perf_counter()
    text = extract_text(data, path.name)
    chunks = [c.text for c in chunk_text(text, chunk_size=chunk_size, chunk_overlap=overlap)]
    t_extract = perf_counter() - t
    t = perf_counter()
    vectors = embedder.embed(chunks)
    t_embed = perf_counter() - t
    sha = hashlib.sha256(data).hexdigest()
    document = {
        "title": PurePath(path.name).stem, "tags": [], "file_name": path.name,
        "source_file_url": f"local://{sha}/{path.name}", "content_sha256": sha,
        "embedding_model": embedder.model, "extracted_chars": len(text),
    }
    rows = [{"chunk_index": i, "chars": len(c), "content": c, "embedding_dim": len(v), "embedding": v}
            for i, (c, v) in enumerate(zip(chunks, vectors))]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"document": document, "chunks": rows}, ensure_ascii=False))

    print("document", json.dumps(document, ensure_ascii=False))
    print(f"chunks {len(rows)} vectors {len(vectors)} dims {sorted({len(v) for v in vectors})} "
          f"tokens {embedder.tokens_used} extract_chunk_s {t_extract:.2f} embed_s {t_embed:.2f}")
    print("chunk_chars", [r["chars"] for r in rows])
    print("saved", out)


def write_local_db(path: Path, embedder: LocalBgeM3Embedder, db_url: str, schema: str) -> None:
    import psycopg
    from psycopg import sql

    from rag_worker import db
    from rag_worker.ingest import ingest_bytes

    if urlparse(db_url).hostname not in LOCAL_HOSTS:
        raise SystemExit("Зөвхөн localhost database зөвшөөрнө")
    if not schema.isidentifier() or schema == "public":
        raise SystemExit("Тусгай тестийн schema нэр өгнө үү (public биш)")
    with psycopg.connect(db_url, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
        # vector төрөл public-д байж болох тул public-ийг араас нь нэмнэ; шинэ хүснэгт schema-д үүснэ.
        conn.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
        db.migrate(conn, embedder.dim)
        result = ingest_bytes(path.read_bytes(), path.name, conn=conn, embedder=embedder,
                              storage=LocalOnlyStorage(), force=True)
        print("ingest_result", result)
        for row in conn.execute(
            "SELECT c.chunk_index, length(c.content), vector_dims(c.embedding) FROM chunks c "
            "WHERE c.document_id = %s ORDER BY c.chunk_index", (result.document_id,)
        ).fetchall():
            print("db_chunk", row)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--chunk-size", type=int, default=1200)
    parser.add_argument("--chunk-overlap", type=int, default=200)
    parser.add_argument("--db-url")
    parser.add_argument("--schema")
    args = parser.parse_args()

    embedder = LocalBgeM3Embedder(args.model_dir)
    dry_run(args.file, embedder, args.out, args.chunk_size, args.chunk_overlap)
    if args.db_url:
        write_local_db(args.file, embedder, args.db_url, args.schema or "")


if __name__ == "__main__":
    main()
