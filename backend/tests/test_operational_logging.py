"""Operational log lines (Phase 8.15): failures are distinguishable in the log, and the log carries no secrets or content."""
import asyncio
import logging

import pytest
from fastapi.testclient import TestClient

from app.documents.embeddings import GeminiEmbeddingProvider
from tests.test_documents_api import POLICY_TXT, build, ask, ready_doc
from tests.helpers import make_settings

SECRET_KEY = "AIzaSyFAKE-operational-log-test-key-0123456789"


def test_startup_summary_reports_states_but_never_the_key(caplog):
    caplog.set_level(logging.INFO, logger="agentvision.startup")
    from app.main import create_app

    settings = make_settings(gemini_api_key=SECRET_KEY)
    with TestClient(create_app(settings)):
        pass
    lines = [r.getMessage() for r in caplog.records if r.name == "agentvision.startup"]
    assert len(lines) == 1 and lines[0].startswith("startup version=")
    assert "database=not_configured" in lines[0] and "research_configured=False" in lines[0]
    assert SECRET_KEY not in caplog.text


def test_insufficient_evidence_is_logged_without_question_or_document_text(caplog):
    caplog.set_level(logging.INFO, logger="agentvision.documents")
    client, _, _, provider = build(rag_min_similarity=0.9)
    doc_id = ready_doc(client)["id"]
    question = "What is the capital of France?"
    r = ask(client, [doc_id], question=question)
    assert r.json()["error"]["code"] == "documents_insufficient_evidence" and provider.calls == []
    text = caplog.text
    assert "documents insufficient evidence request_id=" in text and "min_similarity=0.9" in text
    assert question not in text and POLICY_TXT[:40] not in text


def test_embedding_timeout_is_logged_as_a_timeout(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="agentvision.documents")
    settings = make_settings(gemini_api_key=SECRET_KEY, embedding_timeout_seconds=1)
    provider = GeminiEmbeddingProvider(settings)

    async def never(*a, **k):
        await asyncio.sleep(60)

    class Models:
        embed_content = staticmethod(never)

    class Aio:
        models = Models()

    class Client:
        aio = Aio()

    monkeypatch.setattr(provider, "_get_client", lambda: Client())
    monkeypatch.setattr(asyncio, "wait_for", lambda coro, timeout: _raise_timeout(coro))

    with pytest.raises(Exception) as info:
        asyncio.run(provider.embed(["secret passage text"], "document"))
    assert getattr(info.value, "code", None) == "embedding_timeout"
    assert "embedding call timed out purpose=document" in caplog.text
    assert SECRET_KEY not in caplog.text and "secret passage text" not in caplog.text


def _raise_timeout(coro):
    coro.close()
    raise asyncio.TimeoutError()
