from fastapi.testclient import TestClient

from rag_worker.api import create_app
from rag_worker.generate import GenerationError
from rag_worker.rag import Answer
from rag_worker.retrieve import RetrievedChunk


class FakeService:
    def __init__(self, answer=None, error=None):
        self.questions = []
        self._answer, self._error = answer, error

    def ask(self, question):
        self.questions.append(question)
        if self._error:
            raise self._error
        return self._answer


def client_for(service) -> TestClient:
    return TestClient(create_app(service))


def test_health():
    assert client_for(FakeService()).get("/health").json() == {"ok": True}


def test_ask_returns_answer_and_sources():
    chunk = RetrievedChunk("Building Everyday Bravery", "R2504Q.PDF", 2, "chunk text", 0.61734)
    service = FakeService(Answer("Хөгжүүлж болно.", found=True, chunks=[chunk]))

    response = client_for(service).post("/ask", json={"question": "  Зориг төрөлхийн үү?  "})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Хөгжүүлж болно.",
        "found": True,
        "sources": [
            {"title": "Building Everyday Bravery", "file_name": "R2504Q.PDF", "chunk_index": 2, "similarity": 0.6173}
        ],
    }
    assert service.questions == ["Зориг төрөлхийн үү?"], "асуултын эхэн, төгсгөлийн зай хасагдана"


def test_ask_rejects_empty_and_oversized_questions():
    service = FakeService()
    client = client_for(service)

    for body in ({}, {"question": ""}, {"question": "   "}, {"question": "а" * 2001}):
        assert client.post("/ask", json=body).status_code == 422
    assert service.questions == []


def test_upstream_failure_becomes_502():
    response = client_for(FakeService(error=GenerationError("OpenAI унасан"))).post("/ask", json={"question": "Асуулт"})

    assert response.status_code == 502
    assert "OpenAI унасан" in response.json()["detail"]
