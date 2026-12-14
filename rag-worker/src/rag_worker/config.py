"""Тохиргоог орчны хувьсагчаас уншина. `.env` файл байвал автоматаар ачаална."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class BucketSettings:
    name: str
    endpoint: str
    region: str
    access_key_id: str
    secret_access_key: str


@dataclass(frozen=True)
class Settings:
    database_url: str
    deepinfra_api_key: str
    embedding_model: str
    embedding_dim: int
    embedding_batch_size: int
    chunk_size: int
    chunk_overlap: int
    bucket: BucketSettings | None
    openai_api_key: str
    openai_model: str
    similarity_threshold: float
    top_k: int
    max_upload_mb: int
    mcp_tokens: str = ""  # remote MCP server-ийн token-ууд, `rag_worker.mcp_auth`-ийг үз

    def require_database_url(self) -> str:
        return _required("DATABASE_URL", self.database_url)

    def require_deepinfra_api_key(self) -> str:
        return _required("DEEPINFRA_API_KEY", self.deepinfra_api_key)

    def require_openai_api_key(self) -> str:
        return _required("OPENAI_API_KEY", self.openai_api_key)

    def require_bucket(self) -> BucketSettings:
        if self.bucket is None:
            raise ConfigError("Bucket тохируулаагүй байна: .env-д BUCKET_* хувьсагчдыг бөглөнө үү")
        return self.bucket


def load_settings() -> Settings:
    load_dotenv()
    env = os.environ
    bucket_values = [
        env.get(name, "").strip()
        for name in ("BUCKET_NAME", "BUCKET_ENDPOINT", "BUCKET_ACCESS_KEY_ID", "BUCKET_SECRET_ACCESS_KEY")
    ]
    bucket = None
    if all(bucket_values):
        name, endpoint, access_key_id, secret_access_key = bucket_values
        bucket = BucketSettings(
            name=name,
            endpoint=endpoint,
            region=env.get("BUCKET_REGION", "").strip() or "auto",
            access_key_id=access_key_id,
            secret_access_key=secret_access_key,
        )

    return Settings(
        database_url=env.get("DATABASE_URL", "").strip(),
        deepinfra_api_key=env.get("DEEPINFRA_API_KEY", "").strip(),
        embedding_model=env.get("EMBEDDING_MODEL", "").strip() or "BAAI/bge-m3",
        embedding_dim=_int("EMBEDDING_DIM", 1024),
        embedding_batch_size=_int("EMBEDDING_BATCH_SIZE", 32),
        chunk_size=_int("CHUNK_SIZE", 1200),
        chunk_overlap=_int("CHUNK_OVERLAP", 200),
        bucket=bucket,
        openai_api_key=env.get("OPENAI_API_KEY", "").strip(),
        openai_model=env.get("OPENAI_MODEL", "").strip() or "gpt-4.1",
        similarity_threshold=_float("SIMILARITY_THRESHOLD", 0.50),
        top_k=_int("TOP_K", 5),
        max_upload_mb=_int("MAX_UPLOAD_MB", 25),
        mcp_tokens=env.get("MCP_TOKENS", "").strip(),
    )


def _required(name: str, value: str) -> str:
    if not value:
        raise ConfigError(f"{name} тохируулаагүй байна: .env файлаа шалгана уу")
    return value


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} бүхэл тоо байх ёстой, одоо: {raw!r}") from None


def _float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{name} тоо байх ёстой, одоо: {raw!r}") from None
