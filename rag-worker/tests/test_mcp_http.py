"""Багийнханд өгөх remote MCP server (`rag-worker mcp --http`): token, зөвхөн хайлт ба жагсаалт."""

import dataclasses

import pytest
from starlette.testclient import TestClient
from test_mcp_server import FakeKnowledgeBase

from rag_worker.config import ConfigError, load_settings
from rag_worker.mcp_auth import caller, parse_tokens, token_hash
from rag_worker.mcp_server import http_app

BAT, DORJ = "bat-token", "dorj-token"
TOKENS = f"bat:{token_hash(BAT)}, dorj:{token_hash(DORJ)}"
ACCEPT = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}


def rpc(client, method, params=None, token=BAT):
    headers = {**ACCEPT, **({"Authorization": f"Bearer {token}"} if token else {})}
    body = {"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params is not None else {})}
    return client.post("/mcp", json=body, headers=headers)


@pytest.fixture
def kb():
    return FakeKnowledgeBase()


@pytest.fixture
def client(kb):
    settings = dataclasses.replace(load_settings(), mcp_tokens=TOKENS)
    with TestClient(http_app(settings, kb)) as client:
        yield client


def test_parse_tokens_maps_hash_to_name():
    assert parse_tokens(TOKENS) == {token_hash(BAT): "bat", token_hash(DORJ): "dorj"}
    assert parse_tokens(" , ") == {}


@pytest.mark.parametrize("raw", ["bat", "bat:abc", "bad name:" + "0" * 64])
def test_parse_tokens_rejects_malformed_entries(raw):
    with pytest.raises(ConfigError):
        parse_tokens(raw)


def test_caller_identifies_bearer_token():
    tokens = parse_tokens(TOKENS)
    assert caller({"authorization": f"Bearer {DORJ}"}, tokens) == "dorj"
    assert caller({"authorization": f"bearer  {BAT} "}, tokens) == "bat"
    assert caller({"authorization": "Bearer wrong"}, tokens) is None
    assert caller({"authorization": BAT}, tokens) is None
    assert caller(None, tokens) is None


def test_http_app_requires_tokens():
    with pytest.raises(ConfigError, match="MCP_TOKENS"):
        http_app(dataclasses.replace(load_settings(), mcp_tokens=""), FakeKnowledgeBase())


def test_health_is_public(client):
    assert client.get("/health").json() == {"ok": True}


@pytest.mark.parametrize("token", [None, "wrong"])
def test_rejects_missing_or_unknown_token(client, kb, token):
    response = rpc(client, "tools/call", {"name": "search_knowledge", "arguments": {"query": "q"}}, token=token)

    assert response.status_code == 401
    assert kb.calls == []


def test_team_only_gets_search_and_list(client):
    tools = rpc(client, "tools/list").json()["result"]["tools"]
    assert sorted(tool["name"] for tool in tools) == ["list_documents", "search_knowledge"]


def test_hidden_tools_cannot_be_called(client, kb):
    result = rpc(client, "tools/call", {"name": "add_document", "arguments": {"path": "/etc/hosts"}}).json()

    assert "error" in result or result["result"]["isError"]
    assert kb.calls == []


def test_search_logs_who_asked(client, kb, caplog):
    with caplog.at_level("INFO", logger="rag_worker.mcp"):
        response = rpc(client, "tools/call", {"name": "search_knowledge", "arguments": {"query": "зориг"}}, token=DORJ)

    assert response.json()["result"]["structuredContent"]["results"][0]["title"] == "Building Everyday Bravery"
    assert kb.calls == [("search", "зориг", 5, 0.5)]
    assert "search ← [dorj] зориг" in caplog.messages
