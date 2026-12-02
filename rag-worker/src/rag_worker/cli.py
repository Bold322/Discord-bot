"""Командын мөрийн хэрэгсэл: `rag-worker migrate | chunk | ingest | ask | serve`."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg

from rag_worker import db
from rag_worker.chunker import chunk_text
from rag_worker.config import ConfigError, Settings, load_settings
from rag_worker.embedder import Embedder, EmbeddingError
from rag_worker.extract import ExtractError, extract_text
from rag_worker.generate import GenerationError
from rag_worker.ingest import ingest_file
from rag_worker.rag import build_service
from rag_worker.storage import Storage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rag-worker", description="Файлыг chunk, embedding болгож pgvector-т хадгална")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("migrate", help="Database-д хүснэгтүүдийг үүсгэнэ")

    chunk = commands.add_parser("chunk", help="Файл хэрхэн chunk болохыг харуулна (database, API ашиглахгүй)")
    chunk.add_argument("file", type=Path)
    chunk.add_argument("--limit", type=int, default=5, help="Хэдэн chunk хэвлэх вэ (анхдагч: 5, бүгд: 0)")

    ingest = commands.add_parser("ingest", help="Файлыг chunk, embedding болгож database-д бичнэ")
    ingest.add_argument("files", type=Path, nargs="+")
    ingest.add_argument("--title", help="Баримтын гарчиг (анхдагч: файлын нэр). Нэг файлтай үед л хэрэглэнэ")
    ingest.add_argument("--tag", action="append", default=[], dest="tags", help="Tag, олон удаа өгч болно")
    ingest.add_argument("--force", action="store_true", help="Өмнө орсон файлыг устгаад дахин боловсруулна")

    ask = commands.add_parser("ask", help="Асуултад оруулсан файлуудаас хариулна (backend-ийн урсгалыг шууд ажиллуулна)")
    ask.add_argument("question")

    serve = commands.add_parser("serve", help="Backend HTTP API-г ажиллуулна (POST /ask)")
    serve.add_argument("--port", type=int, default=int(os.environ.get("PORT", 8000)))

    args = parser.parse_args(argv)
    try:
        settings = load_settings()
        if args.command == "migrate":
            return _migrate(settings)
        if args.command == "chunk":
            return _chunk(settings, args.file, args.limit)
        if args.command == "ask":
            return _ask(settings, args.question)
        if args.command == "serve":
            return _serve(settings, args.port)
        if args.title and len(args.files) > 1:
            parser.error("--title-ийг нэг файлтай үед л хэрэглэнэ")
        return _ingest(settings, args.files, args.title, args.tags, args.force)
    except (ConfigError, ExtractError, EmbeddingError, GenerationError, OSError, psycopg.Error) as exc:
        print(f"Алдаа: {exc}", file=sys.stderr)
        return 1


def _migrate(settings: Settings) -> int:
    with db.connect(settings.require_database_url()) as conn:
        db.migrate(conn, settings.embedding_dim)
    print(f"Хүснэгтүүд бэлэн: documents, chunks (embedding: vector({settings.embedding_dim}))")
    return 0


def _chunk(settings: Settings, path: Path, limit: int) -> int:
    text = extract_text(path.read_bytes(), path.name)
    chunks = chunk_text(text, chunk_size=settings.chunk_size, chunk_overlap=settings.chunk_overlap)
    sizes = [len(chunk.text) for chunk in chunks]
    print(
        f"{path.name}: {len(text)} тэмдэгт → {len(chunks)} chunk "
        f"(хамгийн бага {min(sizes)}, дундаж {sum(sizes) // len(sizes)}, хамгийн их {max(sizes)} тэмдэгт; "
        f"CHUNK_SIZE={settings.chunk_size}, CHUNK_OVERLAP={settings.chunk_overlap})"
    )
    for chunk in chunks[: limit or None]:
        print(f"\n--- chunk {chunk.index} ({len(chunk.text)} тэмдэгт) ---\n{chunk.text}")
    return 0


def _ingest(settings: Settings, files: list[Path], title: str | None, tags: list[str], force: bool) -> int:
    embedder = Embedder(
        settings.require_deepinfra_api_key(),
        model=settings.embedding_model,
        dim=settings.embedding_dim,
        batch_size=settings.embedding_batch_size,
    )
    storage = Storage(settings.require_bucket())
    failed = 0

    with db.connect(settings.require_database_url()) as conn:
        for path in files:
            try:
                result = ingest_file(
                    path,
                    conn=conn,
                    embedder=embedder,
                    storage=storage,
                    title=title,
                    tags=tags,
                    chunk_size=settings.chunk_size,
                    chunk_overlap=settings.chunk_overlap,
                    force=force,
                )
            except (ExtractError, EmbeddingError, OSError) as exc:
                failed += 1
                print(f"✗ {path.name}: {exc}", file=sys.stderr)
                continue
            if result.skipped:
                print(f"– {result.file_name}: өмнө нь орсон (document {result.document_id}), алгаслаа. Дахин хийх бол --force")
            else:
                print(f"✓ {result.file_name}: {result.chunk_count} chunk → document {result.document_id}")

    print(f"Embedding-д зарцуулсан token: {embedder.tokens_used}")
    return 1 if failed else 0


def _ask(settings: Settings, question: str) -> int:
    answer = build_service(settings).ask(question)
    print(answer.text)
    if answer.chunks:
        print(f"\nАшигласан chunk-ууд (босго {settings.similarity_threshold}, дээд тал нь {settings.top_k}):")
        for chunk in answer.chunks:
            print(f"  {chunk.similarity:.4f}  {chunk.title} · chunk {chunk.chunk_index}")
    return 0


def _serve(settings: Settings, port: int) -> int:
    import logging

    import uvicorn

    from rag_worker.api import create_app

    # uvicorn зөвхөн өөрийн логийг тохируулдаг: API-ийн логийг (хайлтын similarity г.м.) харуулна.
    logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s: %(message)s")
    app = create_app(build_service(settings))
    # host="" нь IPv4, IPv6 хоёуланг сонсоно: Railway-ийн private network аль алинаар нь холбогдож болно.
    uvicorn.run(app, host="", port=port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
