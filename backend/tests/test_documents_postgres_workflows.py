"""REAL-DATABASE WORKFLOW SUITE (PostgreSQL + pgvector): state changes, failures and recovery end to end.

Classification: integration tests against a real PostgreSQL + pgvector database, NOT live-provider tests.
REAL:   the HTTP API, upload/extraction, the Presidio privacy gate, chunking, PostgresDocumentStore (SQL, transactions,
        leases, ownership filters, the connection pool), the router, response privacy and citation validation.
MOCKED: embeddings (tests.doc_fakes.FakeEmbedder, reported model "fake-embedding") and the answering model (a scripted
        provider). Nothing here calls Gemini or any network service, and no API key is needed.
Synthetic data only. Skipped unless TEST_DATABASE_URL passes tests/pg_guard.py (local host, a "test" database name, not the
application's DATABASE_URL), so the application database is never touched. Only rows created here are deleted (by owner).
"""
import asyncio
import hashlib
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from app.core.errors import AppError
from app.documents.files import Page
from app.documents.store import PostgresDocumentStore
from app.main import create_app
from tests.doc_fakes import FakeEmbedder
from tests.helpers import ScriptedProvider, make_settings, reply
from tests.pg_guard import safe_test_database
from tests.pg_helpers import Forwarder

DSN, SKIP_REASON = safe_test_database()
pytestmark = [pytest.mark.skipif(DSN is None, reason=SKIP_REASON), pytest.mark.real_postgres]

FACT = "The fictional Atlas laboratory was founded in 2042. It is located on the made-up island of Veridian Cay."
OTHER = "The fictional Orchard bakery sells only sourdough bread on Tuesdays and is run by a robot named Biscuit."
QUESTION = "When was the Atlas laboratory founded?"
ANSWER = "The Atlas laboratory was founded in 2042 [D1]."


def hdr(key):
    return {"X-Document-Scope": key}


def owner_of(key):
    return hashlib.sha256(key.encode()).hexdigest()


def sql(query, *args):
    import psycopg

    with psycopg.connect(DSN, autocommit=True) as conn:
        cur = conn.execute(query, args)
        return cur.fetchall() if cur.description else None


def backdate_lease(doc_id, seconds=100_000):
    sql("UPDATE rag_documents SET indexing_started_at = now() - make_interval(secs => %s) WHERE id = %s", seconds, doc_id)


class Env:
    def __init__(self, dsn=DSN):
        settings = make_settings(database_url=dsn, rag_min_similarity=0.1)
        self.app = create_app(settings)
        self.provider = ScriptedProvider("gemini", models=("flash",), script={"flash": [reply(ANSWER)] * 40})
        self.app.state.registry._providers = {"gemini": self.provider}
        self.svc = self.app.state.documents
        self.svc.store = PostgresDocumentStore(dsn)
        self.embedder = self.svc.embedder = FakeEmbedder(768)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.owners: list[str] = []

    def scope(self):
        key = "wf_" + uuid.uuid4().hex + uuid.uuid4().hex[:8]
        self.owners.append(owner_of(key))
        return key

    def upload(self, key, text=FACT, name="notes.txt"):
        r = self.client.post("/api/documents", files={"file": (name, text.encode(), "text/plain")}, headers=hdr(key))
        assert r.status_code == 201, r.text
        return r.json()

    def ask(self, key, ids, question=QUESTION):
        return self.client.post("/api/documents/ask", json={"question": question, "document_ids": ids, "privacy_ack": True}, headers=hdr(key))

    def close(self):
        for owner in self.owners:  # only rows this test created
            sql("DELETE FROM rag_documents WHERE owner_scope = %s", owner)
            sql("DELETE FROM rag_document_events WHERE owner_scope = %s", owner)
        self.svc.store.close()


@pytest.fixture
def env():
    e = Env()
    yield e
    e.close()


def error_code(response):
    return response.json()["error"]["code"]


# ---- workflow: upload -> ready -> ask -> cited -> insufficient evidence -> delete ---------------------------------------------

def test_upload_ask_cite_insufficient_evidence_and_delete_in_order(env):
    a = env.scope()
    doc = env.upload(a)
    assert doc["status"] == "ready" and doc["privacy"]["decision"] == "not_required" and doc["chunk_count"] >= 1

    r = env.ask(a, [doc["id"]])
    data = r.json()
    assert r.status_code == 200 and data["evidence_status"] == "cited" and "2042" in data["answer"]
    top = data["passages"][0]
    assert top["document_id"] == doc["id"] and top["filename"] == "notes.txt" and top["cited"] and "2042" in top["excerpt"]
    assert top["page_number"] is None and top["chunk_index"] == 0  # TXT has no pages

    calls_before = len(env.provider.calls)
    r = env.ask(a, [doc["id"]], "zzqx wvut plorn grelb snarf")  # shares no words with the document
    assert r.status_code == 404 and error_code(r) == "documents_insufficient_evidence"
    assert len(env.provider.calls) == calls_before  # no model call, no invented answer

    assert env.client.delete(f"/api/documents/{doc['id']}", headers=hdr(a)).status_code == 204
    r = env.ask(a, [doc["id"]])
    assert r.status_code == 404 and error_code(r) == "document_not_found"
    assert env.client.get(f"/api/documents/{doc['id']}", headers=hdr(a)).status_code == 404
    assert sql("SELECT count(*) FROM rag_chunks WHERE document_id = %s", doc["id"])[0][0] == 0
    assert sql("SELECT count(*) FROM rag_document_pages WHERE document_id = %s", doc["id"])[0][0] == 0


def test_other_scopes_and_deleted_documents_never_return_evidence(env):
    a, b = env.scope(), env.scope()
    doc_a, doc_b = env.upload(a, FACT, "a.txt"), env.upload(b, FACT, "b.txt")  # identical content, different owners

    assert error_code(env.ask(b, [doc_a["id"]])) == "document_not_found"  # B cannot use A's document at all
    assert env.client.get(f"/api/documents/{doc_a['id']}", headers=hdr(b)).status_code == 404
    assert env.client.delete(f"/api/documents/{doc_a['id']}", headers=hdr(b)).status_code == 404
    assert env.client.post(f"/api/documents/{doc_a['id']}/reindex", headers=hdr(b)).status_code == 404
    assert [d["id"] for d in env.client.get("/api/documents", headers=hdr(b)).json()["documents"]] == [doc_b["id"]]

    own = env.ask(b, [doc_b["id"]]).json()
    assert {p["document_id"] for p in own["passages"]} == {doc_b["id"]}  # only B's own evidence

    assert env.client.delete(f"/api/documents/{doc_a['id']}", headers=hdr(a)).status_code == 204
    after = env.ask(b, [doc_b["id"]]).json()
    assert after["evidence_status"] == "cited"  # B is unaffected by A's deletion
    assert sql("SELECT count(*) FROM rag_chunks WHERE document_id = %s", doc_b["id"])[0][0] >= 1


# ---- listing and retrieval while documents change state --------------------------------------------------------------------------

def test_listing_and_asking_during_state_changes(env):
    a = env.scope()
    owner = owner_of(a)
    ready = env.upload(a)

    # A re-index is running (lease held): the document stays ready and searchable, the list still shows it.
    assert asyncio.run(env.svc.store.claim_indexing(owner, ready["id"], 900)) is True
    assert env.client.get("/api/documents", headers=hdr(a)).json()["documents"][0]["status"] == "ready"
    assert env.ask(a, [ready["id"]]).status_code == 200
    r = env.client.post(f"/api/documents/{ready['id']}/reindex", headers=hdr(a))
    assert r.status_code == 409 and error_code(r) == "document_indexing_in_progress"
    sql("UPDATE rag_documents SET indexing_started_at = NULL WHERE id = %s", ready["id"])

    # A document whose indexing is running right now (fresh lease) cannot be asked, and the list says so.
    busy = asyncio.run(env.svc.store.create_document(owner, filename="busy.txt", file_type="txt", size_bytes=5, pages=[Page(0, None, OTHER)]))
    listed = {d["id"]: d["status"] for d in env.client.get("/api/documents", headers=hdr(a)).json()["documents"]}
    assert listed[busy.id] == "processing" and listed[ready["id"]] == "ready"
    r = env.ask(a, [busy.id])
    assert r.status_code == 409 and error_code(r) == "document_not_ready"

    # Its lease expires (crash): the next listing marks it failed, asking is still refused, and without a privacy
    # decision it cannot be retried (that would skip the review) - only deleted.
    backdate_lease(busy.id)
    listed = {d["id"]: d for d in env.client.get("/api/documents", headers=hdr(a)).json()["documents"]}
    assert listed[busy.id]["status"] == "failed" and listed[busy.id]["error_code"] == "indexing_interrupted"
    assert error_code(env.ask(a, [busy.id])) == "document_not_ready"
    r = env.client.post(f"/api/documents/{busy.id}/reindex", headers=hdr(a))
    assert r.status_code == 409 and error_code(r) == "document_not_reindexable"
    assert env.client.delete(f"/api/documents/{busy.id}", headers=hdr(a)).status_code == 204
    assert [d["id"] for d in env.client.get("/api/documents", headers=hdr(a)).json()["documents"]] == [ready["id"]]


# ---- failed chunk persistence and safe retry -----------------------------------------------------------------------------------------

def test_a_failed_chunk_write_rolls_back_in_the_real_database_and_a_retry_succeeds(env):
    a = env.scope()
    store = env.svc.store
    original = store.store_chunks
    attempts = {"n": 0}

    async def failing_once(owner, document_id, chunks, vectors, model, dimensions):
        attempts["n"] += 1
        if attempts["n"] == 1:  # wrong vector size: the REAL database rejects the INSERT and rolls the transaction back
            vectors = [v[:10] for v in vectors]
        return await original(owner, document_id, chunks, vectors, model, dimensions)

    store.store_chunks = failing_once
    r = env.client.post("/api/documents", files={"file": ("notes.txt", FACT.encode(), "text/plain")}, headers=hdr(a))
    docs = env.client.get("/api/documents", headers=hdr(a)).json()["documents"]
    assert len(docs) == 1, (r.status_code, r.text)
    doc = docs[0]
    assert doc["status"] == "failed" and doc["error_code"] == "documents_database_unavailable" and doc["chunk_count"] == 0
    assert sql("SELECT count(*) FROM rag_chunks WHERE document_id = %s", doc["id"])[0][0] == 0  # nothing half-written
    assert sql("SELECT indexing_started_at IS NULL FROM rag_documents WHERE id = %s", doc["id"])[0][0] is True  # lease released
    assert error_code(env.ask(a, [doc["id"]])) == "document_not_ready"

    retried = env.client.post(f"/api/documents/{doc['id']}/reindex", headers=hdr(a))  # the privacy decision was recorded
    assert retried.status_code == 200 and retried.json()["status"] == "ready" and retried.json()["chunk_count"] >= 1
    assert env.ask(a, [doc["id"]]).status_code == 200


# ---- concurrency and stale-lease recovery ----------------------------------------------------------------------------------------------

def test_concurrent_reindex_requests_run_one_job_against_the_real_database(env):
    a = env.scope()
    owner = owner_of(a)
    doc = env.upload(a)
    original = env.embedder.embed
    runs = {"n": 0}

    async def slow(texts, purpose):
        runs["n"] += 1
        await asyncio.sleep(0.2)  # the first job is still running when the others arrive
        return await original(texts, purpose)

    env.embedder.embed = slow

    async def burst():
        return await asyncio.gather(*[env.svc.reindex(owner, doc["id"], f"r{i}") for i in range(4)], return_exceptions=True)

    results = asyncio.run(burst())
    failures = [r for r in results if isinstance(r, AppError)]
    assert len(failures) == 3 and {f.code for f in failures} == {"document_indexing_in_progress"}, results
    assert runs["n"] == 1  # one embedding run, not four
    versions = sql("SELECT count(DISTINCT index_version) FROM rag_chunks WHERE document_id = %s", doc["id"])[0][0]
    assert versions == 1  # old versions were replaced atomically, never mixed
    assert sql("SELECT indexing_started_at IS NULL FROM rag_documents WHERE id = %s", doc["id"])[0][0] is True


def test_a_crashed_indexing_job_is_recovered_and_retried_without_losing_data(env):
    a = env.scope()
    owner = owner_of(a)
    crashed = asyncio.run(env.svc.store.create_document(owner, filename="crashed.txt", file_type="txt", size_bytes=5, pages=[Page(0, None, FACT)]))
    asyncio.run(env.svc.store.update_document(owner, crashed.id, privacy_decision="not_required"))  # the review had completed

    live = env.client.get(f"/api/documents/{crashed.id}", headers=hdr(a)).json()
    assert live["status"] == "processing"  # a live (fresh) lease is never recovered

    backdate_lease(crashed.id)
    recovered = env.client.get(f"/api/documents/{crashed.id}", headers=hdr(a)).json()
    assert recovered["status"] == "failed" and recovered["error_code"] == "indexing_interrupted"
    assert sql("SELECT count(*) FROM rag_document_pages WHERE document_id = %s", crashed.id)[0][0] == 1  # text kept
    assert sql("SELECT count(*) FROM rag_document_events WHERE document_id = %s AND event = 'indexing_interrupted'", crashed.id)[0][0] == 1

    retried = env.client.post(f"/api/documents/{crashed.id}/reindex", headers=hdr(a))
    assert retried.status_code == 200 and retried.json()["status"] == "ready"
    assert "2042" in env.ask(a, [crashed.id]).json()["answer"]


# ---- the database goes away and comes back ------------------------------------------------------------------------------------------------

def test_database_outage_is_reported_safely_and_service_resumes_when_it_returns():
    fwd = Forwarder(DSN)
    fwd.start()
    env = Env(fwd.dsn)  # the app reaches the database only through the forwarder, which the test can cut and restore
    try:
        a = env.scope()
        doc = env.upload(a)
        assert env.ask(a, [doc["id"]]).status_code == 200
        calls = len(env.provider.calls)

        fwd.stop()  # database unreachable
        r = env.client.get("/api/documents", headers=hdr(a))
        assert r.status_code == 503 and error_code(r) == "documents_database_unavailable"
        assert "password" not in r.text.lower() and "postgres" not in r.text.lower()  # no driver details or credentials
        r = env.ask(a, [doc["id"]])
        assert r.status_code == 503 and error_code(r) == "documents_database_unavailable"
        assert len(env.provider.calls) == calls  # no answer was invented without evidence
        assert env.client.get("/api/ready").json() == {"status": "degraded", "database": "unavailable"}
        assert env.client.get("/health").status_code == 200  # liveness does not depend on the database
        assert env.client.post("/api/chat", json={"messages": [{"role": "user", "content": "hello"}]}).status_code == 200  # chat still works

        fwd.start()  # database back
        deadline, resumed = time.time() + 40, False
        while time.time() < deadline and not resumed:
            resumed = env.client.get("/api/documents", headers=hdr(a)).status_code == 200
            time.sleep(0.5)
        assert resumed, "the service never recovered after the database returned"
        assert [d["status"] for d in env.client.get("/api/documents", headers=hdr(a)).json()["documents"]] == ["ready"]
        assert env.ask(a, [doc["id"]]).status_code == 200  # same data, same answers
        assert env.client.get("/api/ready").json() == {"status": "ok", "database": "ok"}
    finally:
        fwd.start() if fwd._listener is None else None
        env.close()
        fwd.stop()
