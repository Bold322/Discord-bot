"""Backend HTTP API.

    GET  /health  — амьд эсэх
    POST /ask     — {"question": "..."} → {"answer": "...", "found": true, "sources": [...]}
    POST /ingest  — multipart: file (+ title) → chunk, embedding хийж database-д бичнэ

Нэвтрэлтгүй тул зөвхөн Railway-ийн private network дотроос (Discord bot) дуудна:
public domain бүү нээ, дуудлага бүр OpenAI, DeepInfra-ийн төлбөртэй.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Annotated

import psycopg
from fastapi import FastAPI, Form, HTTPException, UploadFile
from pydantic import BaseModel, StringConstraints

from rag_worker.embedder import EmbeddingError
from rag_worker.extract import ExtractError
from rag_worker.generate import GenerationError
from rag_worker.ingest import IngestResult
from rag_worker.rag import RagService
from rag_worker.storage import StorageError

logger = logging.getLogger("rag_worker.api")


class AskRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class Source(BaseModel):
    title: str
    file_name: str
    chunk_index: int
    similarity: float


class AskResponse(BaseModel):
    answer: str
    found: bool
    sources: list[Source]


class IngestResponse(BaseModel):
    file_name: str
    title: str
    document_id: int
    chunk_count: int
    skipped: bool  # ижил агуулгатай файл өмнө нь орсон


def create_app(
    rag: RagService,
    ingest: Callable[[bytes, str, str | None], IngestResult] | None = None,
    *,
    max_upload_bytes: int = 25 * 1024 * 1024,
) -> FastAPI:
    """ingest өгөөгүй бол (bucket тохируулаагүй) /ingest 503 буцаана, /ask хэвээр ажиллана."""
    app = FastAPI(title="RAG backend")

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/ask")
    def ask(request: AskRequest) -> AskResponse:
        logger.info("ask ← %s", _one_line(request.question))
        started = time.monotonic()
        try:
            answer = rag.ask(request.question)
        except (EmbeddingError, GenerationError, psycopg.Error) as exc:
            logger.exception("ask failed")
            raise HTTPException(status_code=502, detail=f"{type(exc).__name__}: {exc}") from exc

        similarities = ", ".join(f"{chunk.similarity:.3f}" for chunk in answer.chunks) or "-"
        titles = ", ".join(dict.fromkeys(chunk.title for chunk in answer.chunks)) or "-"
        logger.info(
            "ask → %s, %d chunk (similarity: %s), %.1fs, эх сурвалж: %s",
            "олдсон" if answer.found else "олдсонгүй",
            len(answer.chunks),
            similarities,
            time.monotonic() - started,
            titles,
        )
        return AskResponse(
            answer=answer.text,
            found=answer.found,
            sources=[
                Source(
                    title=chunk.title,
                    file_name=chunk.file_name,
                    chunk_index=chunk.chunk_index,
                    similarity=round(chunk.similarity, 4),
                )
                for chunk in answer.chunks
            ],
        )

    @app.post("/ingest")
    def ingest_file(file: UploadFile, title: Annotated[str | None, Form()] = None) -> IngestResponse:
        if ingest is None:
            raise HTTPException(status_code=503, detail="Файл оруулах тохиргоо дутуу байна (BUCKET_* хувьсагчид)")

        # Хязгаараас нэг byte илүү уншиж үзнэ: хэт том файлыг бүтнээр нь санах ойд ачаалахгүй.
        data = file.file.read(max_upload_bytes + 1)
        if len(data) > max_upload_bytes:
            limit_mb = max_upload_bytes / (1024 * 1024)
            raise HTTPException(status_code=413, detail=f"Файл хэт том байна (дээд хэмжээ {limit_mb:g} MB)")

        logger.info("ingest ← %s (%d KB)%s", file.filename, len(data) // 1024, f", гарчиг: {title.strip()}" if title and title.strip() else "")
        try:
            result = ingest(data, file.filename or "file", (title or "").strip() or None)
        except ExtractError as exc:
            # Файлын өөрийнх нь асуудал (дэмжихгүй төрөл, текстгүй): хэрэглэгчид шууд харуулж болох мессеж.
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (EmbeddingError, StorageError, psycopg.Error) as exc:
            logger.exception("ingest failed")
            raise HTTPException(status_code=502, detail=f"{type(exc).__name__}: {exc}") from exc

        logger.info(
            "ingest: %s → document %d, %d chunk%s",
            result.file_name,
            result.document_id,
            result.chunk_count,
            " (өмнө нь орсон, алгассан)" if result.skipped else "",
        )
        return IngestResponse(
            file_name=result.file_name,
            title=result.title,
            document_id=result.document_id,
            chunk_count=result.chunk_count,
            skipped=result.skipped,
        )

    return app


def _one_line(text: str, limit: int = 300) -> str:
    """Логт нэг мөрөнд багтаана: олон мөртэй асуулт Railway-ийн логийг тасдахгүй."""
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"
