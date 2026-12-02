import json

import httpx
import pytest

from rag_worker.embedder import Embedder, EmbeddingError

DIM = 4


def vector_for(text: str) -> list[float]:
    return [float(len(text)), 0.0, 0.0, 1.0]


def make_embedder(handler, **kwargs) -> tuple[Embedder, list[float]]:
    sleeps: list[float] = []
    embedder = Embedder(
        "test-key",
        dim=DIM,
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=sleeps.append,
        **kwargs,
    )
    return embedder, sleeps


def ok_response(request: httpx.Request) -> httpx.Response:
    texts = json.loads(request.content)["input"]
    # API дараалал баталгаажуулахгүй гэж үзээд урвуугаар буцаана: index-ээр эрэмбэлэгдэх ёстой.
    data = [{"index": i, "embedding": vector_for(t)} for i, t in enumerate(texts)][::-1]
    return httpx.Response(200, json={"data": data, "usage": {"prompt_tokens": len(texts) * 10}})


def test_embeds_in_batches_and_keeps_input_order():
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        assert request.url == "https://api.deepinfra.com/v1/openai/embeddings"
        assert request.headers["Authorization"] == "Bearer test-key"
        return ok_response(request)

    embedder, _ = make_embedder(handler, batch_size=2)
    texts = ["a", "bb", "ccc", "dddd", "eeeee"]

    assert embedder.embed(texts) == [vector_for(t) for t in texts]
    assert [r["input"] for r in requests] == [["a", "bb"], ["ccc", "dddd"], ["eeeee"]]
    assert all(r["model"] == "BAAI/bge-m3" and r["encoding_format"] == "float" for r in requests)
    assert embedder.tokens_used == 50


def test_retries_rate_limit_with_backoff():
    responses = iter([httpx.Response(429, text="slow down"), httpx.Response(503, text="busy")])

    def handler(request: httpx.Request) -> httpx.Response:
        return next(responses, None) or ok_response(request)

    embedder, sleeps = make_embedder(handler)

    assert embedder.embed(["hello"]) == [vector_for("hello")]
    assert sleeps == [1, 2]


def test_auth_error_fails_without_retry():
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(401, text="invalid api key")

    embedder, sleeps = make_embedder(handler)

    with pytest.raises(EmbeddingError, match="HTTP 401"):
        embedder.embed(["hello"])
    assert calls == 1
    assert sleeps == []


def test_gives_up_after_max_retries():
    embedder, sleeps = make_embedder(lambda request: httpx.Response(500, text="boom"), max_retries=2)

    with pytest.raises(EmbeddingError, match="HTTP 500"):
        embedder.embed(["hello"])
    assert sleeps == [1, 2]


def test_wrong_dimension_is_rejected():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1, 0.2]}]})

    embedder, _ = make_embedder(handler)

    with pytest.raises(EmbeddingError, match="EMBEDDING_DIM=4"):
        embedder.embed(["hello"])
