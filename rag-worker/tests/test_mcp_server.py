from datetime import UTC, datetime

import anyio
import pytest

from rag_worker.db import DocumentSummary
from rag_worker.embedder import EmbeddingError
from rag_worker.extract import ExtractError
from mcp.server.mcpserver.exceptions import ToolError

from rag_worker.ingest import IngestResult
from rag_worker.mcp_server import create_server
from rag_worker.rag import Answer
from rag_worker.retrieve import RetrievedChunk

CHUNK = RetrievedChunk("Building Everyday Bravery", "R2504Q.PDF", 2, "Courage is not an innate trait.", 0.61734)


class FakeKnowledgeBase:
    def __init__(self, *, chunks=(CHUNK,), error=None):
        self.calls = []
        self._chunks = list(chunks)
        self._error = error

    def _record(self, *call):
        self.calls.append(call)
        if self._error:
            raise self._error

    def search(self, query, *, top_k, threshold):
        self._record("search", query, top_k, threshold)
        return self._chunks

    def ask(self, question):
        self._record("ask", question)
        return Answer("Зориг бол хөгжүүлж болох чадвар.", found=True, chunks=self._chunks)

    def ingest(self, data, file_name, title):
        self._record("ingest", data, file_name, title)
        return IngestResult(file_name, title or "lesson", 7, chunk_count=3, skipped=False)

    def documents(self):
        self._record("documents")
        created = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
        return [DocumentSummary(7, "Хичээл 1", "lesson.md", ["ai"], 3, created)]


def call(kb, tool, arguments=None, **options):
    server = create_server(kb, **options)
    return anyio.run(server.call_tool, tool, arguments or {})


def structured(result):
    assert not result.is_error, result.content
    return result.structured_content


def error_text(kb, tool, arguments=None, **options):
    """MCPServer.call_tool нь алдааг ToolError болгож шиднэ, протоколын давхарга isError хариу болгодог."""
    with pytest.raises(ToolError) as info:
        call(kb, tool, arguments, **options)
    return str(info.value)


def test_lists_the_four_tools():
    server = create_server(FakeKnowledgeBase())
    tools = {tool.name: tool for tool in anyio.run(server.list_tools)}

    assert set(tools) == {"search_knowledge", "ask_knowledge", "add_document", "list_documents"}
    assert tools["search_knowledge"].annotations.read_only_hint is True
    assert tools["add_document"].annotations.read_only_hint is False


def test_search_uses_server_defaults_and_returns_excerpts():
    kb = FakeKnowledgeBase()
    out = structured(call(kb, "search_knowledge", {"query": "  зориг  "}, default_threshold=0.5, default_top_k=5))

    assert kb.calls == [("search", "зориг", 5, 0.5)]
    assert out == {
        "min_similarity": 0.5,
        "results": [
            {
                "title": "Building Everyday Bravery",
                "file_name": "R2504Q.PDF",
                "chunk_index": 2,
                "similarity": 0.6173,
                "content": "Courage is not an innate trait.",
            }
        ],
    }


def test_search_accepts_lower_threshold_and_hints_when_empty():
    kb = FakeKnowledgeBase(chunks=[])
    out = structured(call(kb, "search_knowledge", {"query": "q", "top_k": 10, "min_similarity": 0.4}))

    assert kb.calls == [("search", "q", 10, 0.4)]
    assert out["results"] == []
    assert "lower min_similarity" in out["note"]


def test_search_rejects_out_of_range_arguments():
    kb = FakeKnowledgeBase()
    assert error_text(kb, "search_knowledge", {"query": "q", "top_k": 0})
    assert error_text(kb, "search_knowledge", {"query": "q", "min_similarity": 1.5})
    assert kb.calls == []


def test_ask_returns_answer_and_sources():
    out = structured(call(FakeKnowledgeBase(), "ask_knowledge", {"question": "Зориг гэж юу вэ?"}))

    assert out["answer"] == "Зориг бол хөгжүүлж болох чадвар."
    assert out["found"] is True
    assert out["sources"][0]["title"] == "Building Everyday Bravery"
    assert "content" not in out["sources"][0]


def test_add_document_reads_the_file(tmp_path):
    file = tmp_path / "lesson.md"
    file.write_text("# Хичээл", encoding="utf-8")
    kb = FakeKnowledgeBase()

    out = structured(call(kb, "add_document", {"path": str(file), "title": " Хичээл 1 "}))

    assert kb.calls == [("ingest", "# Хичээл".encode(), "lesson.md", "Хичээл 1")]
    assert out == {"file_name": "lesson.md", "title": "Хичээл 1", "document_id": 7, "chunk_count": 3, "skipped": False}


@pytest.mark.parametrize(
    ("path", "message"),
    [("relative.md", "must be absolute"), ("/nonexistent/x.md", "file not found")],
)
def test_add_document_rejects_bad_paths(path, message):
    kb = FakeKnowledgeBase()
    assert message in error_text(kb, "add_document", {"path": path})
    assert kb.calls == []


def test_add_document_rejects_too_large_files(tmp_path):
    file = tmp_path / "big.txt"
    file.write_bytes(b"x" * 11)
    kb = FakeKnowledgeBase()

    assert "limit" in error_text(kb, "add_document", {"path": str(file)}, max_upload_bytes=10)
    assert kb.calls == []


def test_list_documents():
    out = structured(call(FakeKnowledgeBase(), "list_documents"))

    assert out == {
        "count": 1,
        "documents": [
            {
                "id": 7,
                "title": "Хичээл 1",
                "file_name": "lesson.md",
                "tags": ["ai"],
                "chunk_count": 3,
                "created_at": "2026-12-02T12:00:00+00:00",
            }
        ],
    }


@pytest.mark.parametrize(
    ("error", "tool", "arguments"),
    [
        (EmbeddingError("DeepInfra HTTP 401"), "search_knowledge", {"query": "q"}),
        (ExtractError("PDF-д текст алга"), "ask_knowledge", {"question": "q"}),
    ],
)
def test_known_errors_reach_the_model(error, tool, arguments):
    text = error_text(FakeKnowledgeBase(error=error), tool, arguments)
    assert type(error).__name__ in text
    assert str(error) in text
