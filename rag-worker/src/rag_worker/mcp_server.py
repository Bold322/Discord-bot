"""MCP server: RAG мэдлэгийн санг Claude Code (болон бусад MCP client)-д tool болгон өгнө.

    search_knowledge  асуулттай төстэй chunk-уудыг буцаана (зөвхөн embedding, OpenAI ашиглахгүй)
    ask_knowledge     `/asuult`-тай ижил: chunk хайж OpenAI-аар хариулт үүсгэнэ
    add_document      local файлыг chunk, embedding болгож мэдлэгийн санд нэмнэ (`/file-up`-тай ижил)
    list_documents    оруулсан баримтуудын жагсаалт

Хоёр горимтой:
    `rag-worker mcp`         stdio, таны Mac дээр, бүх 4 tool. stdout нь MCP протоколынх тул энд print бүү хий.
    `rag-worker mcp --http`  Railway `rag-mcp` service, багийнханд: зөвхөн search_knowledge, list_documents,
                             хүн бүр өөрийн token-оор (`rag_worker.mcp_auth`).
Claude Code-д холбохыг README-ийн «MCP server» хэсгээс үзнэ.
Tool-уудын тайлбар нь model-д зориулсан prompt тул англиар бичсэн.

`from __future__ import annotations` бүү нэм: tool-ын annotation дотор `create_server`-ийн
хувьсагч (default_threshold) ашигладаг тул MCPServer түүнийг string-ээс эргүүлж уншиж чадахгүй.
"""

import logging
from collections.abc import Callable, Mapping
from functools import cached_property
from pathlib import Path
from typing import Annotated, Any, Protocol

import psycopg
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import ToolAnnotations
from pydantic import Field

from rag_worker import db, mcp_auth, retrieve
from rag_worker.config import ConfigError, Settings
from rag_worker.embedder import Embedder, EmbeddingError
from rag_worker.extract import ExtractError
from rag_worker.generate import GenerationError
from rag_worker.ingest import IngestResult, build_ingestor
from rag_worker.rag import Answer, RagService, build_service
from rag_worker.retrieve import RetrievedChunk
from rag_worker.storage import StorageError

logger = logging.getLogger("rag_worker.mcp")

# Эдгээр алдааны мессежийг model-д харуулна (бусад нь "Error executing tool" л болж очно).
_REPORTED_ERRORS = (
    ConfigError,
    EmbeddingError,
    ExtractError,
    GenerationError,
    StorageError,
    OSError,
    psycopg.Error,
)

_ABOUT = """\
Knowledge base of documents (PDF, DOCX, Markdown, text; mostly Mongolian, some English) that users \
added through the Discord bot's /file-up command. Use it when a question may be answered by those documents."""
_SIMILARITY = """\
Similarity is cosine similarity of BAAI/bge-m3 embeddings: relevant excerpts usually score 0.47-0.67, \
unrelated ones 0.30-0.39."""
INSTRUCTIONS = f"""{_ABOUT}
Prefer search_knowledge and answer from the returned excerpts yourself; use ask_knowledge only when the \
user wants the bot's own /asuult answer. {_SIMILARITY}"""
SEARCH_ONLY_INSTRUCTIONS = f"""{_ABOUT}
Search with search_knowledge and answer from the returned excerpts yourself, citing the document titles. \
{_SIMILARITY}"""


class KnowledgeBase(Protocol):
    def search(self, query: str, *, top_k: int, threshold: float) -> list[RetrievedChunk]: ...

    def ask(self, question: str) -> Answer: ...

    def ingest(self, data: bytes, file_name: str, title: str | None) -> IngestResult: ...

    def documents(self) -> list[db.DocumentSummary]: ...


class SettingsKnowledgeBase:
    """Жинхэнэ DeepInfra, pgvector, OpenAI, bucket-тай холбогдоно.

    Хэсэг бүрийг анх хэрэглэх үед үүсгэнэ: жишээ нь OPENAI_API_KEY байхгүй ч search ажиллана.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @cached_property
    def _embedder(self) -> Embedder:
        s = self._settings
        return Embedder(s.require_deepinfra_api_key(), model=s.embedding_model, dim=s.embedding_dim)

    @cached_property
    def _rag(self) -> RagService:
        return build_service(self._settings)

    @cached_property
    def _ingest(self):
        return build_ingestor(self._settings)

    def search(self, query: str, *, top_k: int, threshold: float) -> list[RetrievedChunk]:
        embedding = self._embedder.embed([query])[0]
        with db.connect(self._settings.require_database_url()) as conn:
            return retrieve.search(conn, embedding, threshold=threshold, top_k=top_k)

    def ask(self, question: str) -> Answer:
        return self._rag.ask(question)

    def ingest(self, data: bytes, file_name: str, title: str | None) -> IngestResult:
        return self._ingest(data, file_name, title)

    def documents(self) -> list[db.DocumentSummary]:
        with db.connect(self._settings.require_database_url()) as conn:
            return db.list_documents(conn)


def create_server(
    kb: KnowledgeBase,
    *,
    search_only: bool = False,
    identify: Callable[[Mapping[str, str] | None], str | None] = lambda headers: None,
    default_threshold: float = 0.50,
    default_top_k: int = 5,
    max_upload_bytes: int = 25 * 1024 * 1024,
) -> MCPServer:
    """search_only: зөвхөн search_knowledge, list_documents (багийнханд өгөх remote server).
    identify: HTTP header-ээс дуудсан хүний нэрийг олно (логт бичнэ), stdio дээр None → "local".
    """
    server = MCPServer(
        "rag", instructions=SEARCH_ONLY_INSTRUCTIONS if search_only else INSTRUCTIONS, log_level="WARNING"
    )

    def who(ctx: Context) -> str:
        try:
            headers = ctx.headers
        except ValueError:  # request-ийн гадна (тестэд шууд call_tool дуудахад)
            headers = None
        return identify(headers) or "local"

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def search_knowledge(
        ctx: Context,
        query: Annotated[str, Field(min_length=1, max_length=2000, description="Question or search text, any language")],
        top_k: Annotated[int, Field(ge=1, le=20, description="Maximum number of excerpts to return")] = default_top_k,
        min_similarity: Annotated[
            float | None,
            Field(ge=0, le=1, description=f"Minimum cosine similarity (default {default_threshold})"),
        ] = None,
    ) -> dict[str, Any]:
        """Semantic search over the knowledge base. Returns the most similar document excerpts with their
        source and similarity score, most similar first. Only embeds the query (no LLM call), so it is cheap.
        If nothing is returned, retry with a lower min_similarity such as 0.4 before concluding the
        documents do not cover the question."""
        threshold = default_threshold if min_similarity is None else min_similarity
        logger.info("search ← [%s] %s", who(ctx), _one_line(query))
        chunks = _run(lambda: kb.search(query.strip(), top_k=top_k, threshold=threshold))
        logger.info(
            "search → [%s] %d chunk (similarity: %s)",
            who(ctx),
            len(chunks),
            ", ".join(f"{c.similarity:.3f}" for c in chunks) or "-",
        )
        result: dict[str, Any] = {
            "min_similarity": threshold,
            "results": [
                {
                    "title": c.title,
                    "file_name": c.file_name,
                    "chunk_index": c.chunk_index,
                    "similarity": round(c.similarity, 4),
                    "content": c.content,
                }
                for c in chunks
            ],
        }
        if not chunks:
            result["note"] = f"No excerpt reached similarity {threshold}. Try a lower min_similarity."
        return result

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
    def list_documents(ctx: Context) -> dict[str, Any]:
        """List every document in the knowledge base with its chunk count, newest first."""
        logger.info("list_documents ← [%s]", who(ctx))
        documents = _run(kb.documents)
        return {
            "count": len(documents),
            "documents": [
                {
                    "id": d.id,
                    "title": d.title,
                    "file_name": d.file_name,
                    "tags": d.tags,
                    "chunk_count": d.chunk_count,
                    "created_at": d.created_at.isoformat(),
                }
                for d in documents
            ],
        }

    if search_only:
        return server

    @server.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
    def ask_knowledge(
        ctx: Context,
        question: Annotated[str, Field(min_length=1, max_length=2000)],
    ) -> dict[str, Any]:
        """Answer a question exactly like the Discord bot's /asuult command: retrieve excerpts, then have the
        bot's OpenAI model write an answer grounded in them (in the question's language). Costs an OpenAI
        call; prefer search_knowledge unless the user wants the bot's answer. found=false means no excerpt
        passed the similarity threshold and the answer is a fixed "not found" message."""
        logger.info("ask ← [%s] %s", who(ctx), _one_line(question))
        answer = _run(lambda: kb.ask(question.strip()))
        return {
            "answer": answer.text,
            "found": answer.found,
            "sources": [
                {
                    "title": c.title,
                    "file_name": c.file_name,
                    "chunk_index": c.chunk_index,
                    "similarity": round(c.similarity, 4),
                }
                for c in answer.chunks
            ],
        }

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True))
    def add_document(
        ctx: Context,
        path: Annotated[str, Field(description="Absolute path of a local .pdf, .docx, .md or .txt file")],
        title: Annotated[str | None, Field(max_length=300, description="Document title (default: file name)")] = None,
    ) -> dict[str, Any]:
        """Add a local file to the knowledge base, like the bot's /file-up command: extract text, chunk,
        embed, store chunks in the database and the original file in the bucket. Everyone using the bot can
        then retrieve it, so only add files the user asked to add. A file with identical content that was
        added before is skipped (skipped=true). Scanned PDFs without a text layer are rejected."""
        file = Path(path).expanduser()
        if not file.is_absolute():
            raise ToolError(f"path must be absolute, got {path!r}")
        if not file.is_file():
            raise ToolError(f"file not found: {file}")
        size = file.stat().st_size
        if size > max_upload_bytes:
            raise ToolError(f"file is {size / 1024 / 1024:.1f} MB, the limit is {max_upload_bytes / 1024 / 1024:g} MB")

        result = _run(lambda: kb.ingest(file.read_bytes(), file.name, (title or "").strip() or None))
        logger.info(
            "add_document [%s]: %s → document %d (%d chunk)",
            who(ctx),
            result.file_name,
            result.document_id,
            result.chunk_count,
        )
        return {
            "file_name": result.file_name,
            "title": result.title,
            "document_id": result.document_id,
            "chunk_count": result.chunk_count,
            "skipped": result.skipped,
        }

    return server


def _run(action):
    """Тохиргоо, сүлжээ, файлын алдааг model уншиж ойлгох ToolError болгоно."""
    try:
        return action()
    except _REPORTED_ERRORS as exc:
        logger.warning("tool failed: %s: %s", type(exc).__name__, exc)
        raise ToolError(f"{type(exc).__name__}: {exc}") from exc


def _one_line(text: str, limit: int = 300) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _server_for(settings: Settings, kb: KnowledgeBase | None = None, **options) -> MCPServer:
    return create_server(
        kb or SettingsKnowledgeBase(settings),
        default_threshold=settings.similarity_threshold,
        default_top_k=settings.top_k,
        max_upload_bytes=settings.max_upload_mb * 1024 * 1024,
        **options,
    )


def run_stdio(settings: Settings) -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")  # stderr руу
    _server_for(settings).run("stdio")


def http_app(settings: Settings, kb: KnowledgeBase | None = None):
    """Багийнханд өгөх remote server: `POST /mcp` (token шаардана), `GET /health`."""
    tokens = mcp_auth.parse_tokens(settings.mcp_tokens)
    if not tokens:
        raise ConfigError("MCP_TOKENS хоосон: `rag-worker mcp-token <нэр>`-ээр token үүсгэж нэмнэ үү")
    server = _server_for(settings, kb, search_only=True, identify=lambda headers: mcp_auth.caller(headers, tokens))
    # Stateless: Railway дахин асахад client-ийн session алдагдахгүй. DNS rebinding хамгаалалт нь
    # localhost дээрх server-т зориулагдсан, энд token хамгаална.
    app = server.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    # Stateless горимд хүсэлт бүрийн дараа "Terminating session: None" гэж бичдэг: логийг бохирдуулна.
    logging.getLogger("mcp.server.streamable_http").setLevel(logging.WARNING)
    return mcp_auth.BearerAuth(app, tokens)
