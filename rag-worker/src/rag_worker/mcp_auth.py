"""Remote MCP server-ийн (Railway `rag-mcp`) нэвтрэлт: хүн бүрт тусдаа bearer token.

MCP_TOKENS=нэр:sha256,нэр:sha256  — token-ийг өөрийг нь биш, SHA-256 hash-ийг нь хадгална.
Шинэ хүнд token үүсгэх: `rag-worker mcp-token <нэр>`. Хандалтыг цуцлах: тэр хүний мөрийг хасна.
"""

import hashlib
import json
import re
import secrets
from collections.abc import Mapping

from rag_worker.config import ConfigError

_NAME = re.compile(r"[A-Za-z0-9_.-]{1,40}")
_HASH = re.compile(r"[0-9a-f]{64}")


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def valid_name(name: str) -> bool:
    return bool(_NAME.fullmatch(name))


def parse_tokens(raw: str) -> dict[str, str]:
    """`нэр:hash,...` → {hash: нэр}. Буруу бичсэн мөр байвал ConfigError (чимээгүй алгасахгүй)."""
    tokens: dict[str, str] = {}
    for entry in filter(None, (part.strip() for part in raw.split(","))):
        name, _, digest = entry.partition(":")
        name, digest = name.strip(), digest.strip().lower()
        if not valid_name(name) or not _HASH.fullmatch(digest):
            raise ConfigError(f"MCP_TOKENS-ийн буруу мөр: {entry[:20]!r}… (хэлбэр нь нэр:sha256)")
        tokens[digest] = name
    return tokens


def caller(headers: Mapping[str, str] | None, tokens: Mapping[str, str]) -> str | None:
    """Authorization header-ийн token хэнийх болохыг буцаана, танихгүй бол None."""
    if not headers:
        return None
    scheme, _, token = (headers.get("authorization") or "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return tokens.get(token_hash(token.strip()))


class BearerAuth:
    """ASGI middleware: `/health`-ээс бусад бүх HTTP хүсэлтэд хүчинтэй token шаардана."""

    def __init__(self, app, tokens: Mapping[str, str]) -> None:
        self._app = app
        self._tokens = tokens

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":  # lifespan
            return await self._app(scope, receive, send)
        if scope["path"] == "/health":
            return await _json(send, 200, {"ok": True})

        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope["headers"]}
        if caller(headers, self._tokens) is None:
            return await _json(send, 401, {"error": "unauthorized"}, [(b"www-authenticate", b"Bearer")])
        await self._app(scope, receive, send)


async def _json(send, status: int, body: dict, extra_headers: list[tuple[bytes, bytes]] = ()) -> None:
    payload = json.dumps(body).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode()), *extra_headers],
        }
    )
    await send({"type": "http.response.body", "body": payload})
