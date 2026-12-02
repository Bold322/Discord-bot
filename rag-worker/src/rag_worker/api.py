"""Backend HTTP API.

    GET  /health  — амьд эсэх
    POST /ask     — {"question": "..."} → {"answer": "...", "found": true, "sources": [...]}

Нэвтрэлтгүй тул зөвхөн Railway-ийн private network дотроос (Discord bot) дуудна:
public domain бүү нээ, дуудлага бүр OpenAI-ийн төлбөртэй.
"""

from __future__ import annotations

import logging
from typing import Annotated

import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, StringConstraints

from rag_worker.embedder import EmbeddingError
from rag_worker.generate import GenerationError
from rag_worker.rag import RagService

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


def create_app(rag: RagService) -> FastAPI:
    app = FastAPI(title="RAG backend")

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/ask")
    def ask(request: AskRequest) -> AskResponse:
        try:
            answer = rag.ask(request.question)
        except (EmbeddingError, GenerationError, psycopg.Error) as exc:
            logger.exception("ask failed")
            raise HTTPException(status_code=502, detail=f"{type(exc).__name__}: {exc}") from exc

        similarities = ", ".join(f"{chunk.similarity:.3f}" for chunk in answer.chunks) or "-"
        logger.info("ask: %d chunk (similarity: %s)", len(answer.chunks), similarities)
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

    return app
