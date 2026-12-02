"""Backend-ийн үндсэн урсгал: асуулт → embedding → хайлт → prompt → model → хариулт."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from rag_worker import db, retrieve
from rag_worker.config import Settings
from rag_worker.embedder import Embedder
from rag_worker.generate import Generator
from rag_worker.prompt import NOT_FOUND_ANSWER, SYSTEM_PROMPT, build_user_message
from rag_worker.retrieve import RetrievedChunk


class EmbedderLike(Protocol):
    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class GeneratorLike(Protocol):
    def generate(self, system_prompt: str, user_message: str) -> str: ...


@dataclass(frozen=True)
class Answer:
    text: str
    found: bool  # босгыг давсан chunk олдсон эсэх
    chunks: list[RetrievedChunk]  # хариултад ашигласан chunk-ууд, хамгийн төстэй нь эхэндээ


class RagService:
    def __init__(
        self,
        *,
        embedder: EmbedderLike,
        generator: GeneratorLike,
        search: Callable[[list[float]], list[RetrievedChunk]],
    ) -> None:
        self._embedder = embedder
        self._generator = generator
        self._search = search

    def ask(self, question: str) -> Answer:
        # Асуултыг chunk-уудтай ижил model-оор embedding болгоно: тэгж байж харьцуулж болно.
        embedding = self._embedder.embed([question])[0]
        chunks = self._search(embedding)
        if not chunks:
            # Хамааралтай chunk байхгүй бол model-оос асуухгүй: зохиомол хариулт гарахаас сэргийлнэ.
            return Answer(NOT_FOUND_ANSWER, found=False, chunks=[])

        text = self._generator.generate(SYSTEM_PROMPT, build_user_message(question, chunks))
        return Answer(text, found=True, chunks=chunks)


def build_service(settings: Settings) -> RagService:
    """Жинхэнэ DeepInfra, pgvector, OpenAI-тай холбогдсон service. Тохиргоо дутуу бол ConfigError."""
    database_url = settings.require_database_url()
    embedder = Embedder(
        settings.require_deepinfra_api_key(),
        model=settings.embedding_model,
        dim=settings.embedding_dim,
    )
    generator = Generator(settings.require_openai_api_key(), model=settings.openai_model)

    def search(embedding: list[float]) -> list[RetrievedChunk]:
        with db.connect(database_url) as conn:
            return retrieve.search(
                conn, embedding, threshold=settings.similarity_threshold, top_k=settings.top_k
            )

    return RagService(embedder=embedder, generator=generator, search=search)
