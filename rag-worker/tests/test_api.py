from fastapi.testclient import TestClient

from rag_worker.api import create_app
from rag_worker.embedder import EmbeddingError
from rag_worker.extract import ExtractError
from rag_worker.generate import GenerationError
from rag_worker.ingest import IngestResult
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


def test_ask_logs_question_and_result(caplog):
    chunk = RetrievedChunk("Building Everyday Bravery", "R2504Q.PDF", 2, "chunk text", 0.61734)
    service = FakeService(Answer("Хөгжүүлж болно.", found=True, chunks=[chunk, chunk]))

    with caplog.at_level("INFO", logger="rag_worker.api"):
        client_for(service).post("/ask", json={"question": "Зориг\nтөрөлхийн үү?"})

    received, answered = [r.getMessage() for r in caplog.records]
    assert received == "ask ← Зориг төрөлхийн үү?", "олон мөртэй асуулт нэг мөр болно"
    assert answered.startswith("ask → олдсон, 2 chunk (similarity: 0.617, 0.617), ")
    assert answered.endswith("эх сурвалж: Building Everyday Bravery"), "гарчиг давхардахгүй"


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


# ---------- POST /ingest ----------


class FakeIngest:
    def __init__(self, error=None, skipped=False):
        self.calls = []
        self._error, self._skipped = error, skipped

    def __call__(self, data, file_name, title=None):
        self.calls.append((data, file_name, title))
        if self._error:
            raise self._error
        return IngestResult(file_name, title or "Хуучин гарчиг", 7, 0 if self._skipped else 3, self._skipped)


def upload(ingest, *, content=b"file bytes", name="хичээл.md", title=None, **app_options):
    client = TestClient(create_app(FakeService(), ingest, **app_options))
    data = {} if title is None else {"title": title}
    return client.post("/ingest", files={"file": (name, content, "text/markdown")}, data=data)


def test_ingest_passes_file_and_title_and_returns_result():
    ingest = FakeIngest()

    response = upload(ingest, title="  Хичээл 1  ")

    assert response.status_code == 200
    assert response.json() == {
        "file_name": "хичээл.md",
        "title": "Хичээл 1",
        "document_id": 7,
        "chunk_count": 3,
        "skipped": False,
    }
    assert ingest.calls == [(b"file bytes", "хичээл.md", "Хичээл 1")]


def test_ingest_without_title_passes_none():
    ingest = FakeIngest(skipped=True)

    response = upload(ingest, title="   ")

    assert ingest.calls == [(b"file bytes", "хичээл.md", None)]
    assert response.json()["skipped"] is True


def test_ingest_reports_file_problems_as_400_with_the_reason():
    response = upload(FakeIngest(error=ExtractError("'.xlsx' төрлийг дэмжихгүй")), name="a.xlsx")

    assert response.status_code == 400
    assert response.json() == {"detail": "'.xlsx' төрлийг дэмжихгүй"}


def test_ingest_upstream_failure_becomes_502():
    assert upload(FakeIngest(error=EmbeddingError("DeepInfra унасан"))).status_code == 502


def test_ingest_rejects_files_over_the_size_limit_without_processing():
    ingest = FakeIngest()

    assert upload(ingest, content=b"x" * 11, max_upload_bytes=10).status_code == 413
    assert upload(ingest, content=b"x" * 10, max_upload_bytes=10).status_code == 200
    assert [len(data) for data, _, _ in ingest.calls] == [10]


def test_ingest_is_unavailable_when_not_configured():
    assert upload(None).status_code == 503
