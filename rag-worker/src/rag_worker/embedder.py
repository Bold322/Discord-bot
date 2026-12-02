"""Текстийг DeepInfra-ийн OpenAI-тэй нийцтэй API-аар embedding вектор болгоно.

Docs: https://docs.deepinfra.com/apis/embeddings
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence

import httpx

DEEPINFRA_BASE_URL = "https://api.deepinfra.com/v1/openai"
# Түр зуурын алдаа: дахин оролдоход амжилттай болох магадлалтай.
_RETRY_STATUS = {408, 429, 500, 502, 503, 504}


class EmbeddingError(RuntimeError):
    pass


class Embedder:
    def __init__(
        self,
        api_key: str,
        *,
        model: str = "BAAI/bge-m3",
        dim: int = 1024,
        batch_size: int = 32,
        base_url: str = DEEPINFRA_BASE_URL,
        max_retries: int = 4,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self.dim = dim
        self.batch_size = batch_size
        self.tokens_used = 0  # DeepInfra-ийн тооцсон нийт token (төлбөр үүгээр бодогдоно)
        self._url = f"{base_url.rstrip('/')}/embeddings"
        self._headers = {"Authorization": f"Bearer {api_key}"}
        self._max_retries = max_retries
        self._client = client or httpx.Client(timeout=60)
        self._sleep = sleep

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Текст бүрт нэг вектор буцаана, дараалал нь оролттой ижил."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            vectors.extend(self._embed_batch(list(texts[start : start + self.batch_size])))
        return vectors

    def _embed_batch(self, batch: list[str]) -> list[list[float]]:
        body = self._post({"model": self.model, "input": batch, "encoding_format": "float"})
        items = sorted(enumerate(body.get("data", [])), key=lambda pair: pair[1].get("index", pair[0]))
        vectors = [item["embedding"] for _, item in items]

        if len(vectors) != len(batch):
            raise EmbeddingError(f"{len(batch)} текст илгээхэд {len(vectors)} вектор ирлээ")
        for vector in vectors:
            if len(vector) != self.dim:
                raise EmbeddingError(
                    f"{self.model} {len(vector)} хэмжээст вектор буцаалаа, харин EMBEDDING_DIM={self.dim}"
                )

        self.tokens_used += body.get("usage", {}).get("prompt_tokens", 0)
        return vectors

    def _post(self, payload: dict) -> dict:
        error = ""
        for attempt in range(self._max_retries + 1):
            try:
                response = self._client.post(self._url, json=payload, headers=self._headers)
            except httpx.TransportError as exc:
                error = f"сүлжээний алдаа: {exc}"
            else:
                if response.status_code == 200:
                    return response.json()
                error = f"HTTP {response.status_code}: {response.text[:300]}"
                if response.status_code not in _RETRY_STATUS:
                    break
            if attempt < self._max_retries:
                self._sleep(2**attempt)
        raise EmbeddingError(f"DeepInfra embedding хүсэлт амжилтгүй боллоо ({error})")
