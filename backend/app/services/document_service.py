from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from app.core.config import Settings
from app.core.errors import AppError
from app.documents.chunking import chunk_pages
from app.documents.embeddings import EmbeddingError, EmbeddingProvider
from app.documents import retrieval as select
from app.documents.files import Context, DocumentError, Extraction, Page, detect_type, extract_document, sanitize_filename
from app.documents.ocr import Cancelled, TesseractEngine
from app.documents.grounding import SYSTEM_INSTRUCTION, Passage, build_user_message, check_citations, dedupe, make_passages, report_isolated
from app.documents.store import DocumentRecord, DocumentStore, RetrievedChunk, StoreNotMigrated, StoreUnavailable
from app.privacy.policy import PolicyEngine
from app.router.classifier import TaskClassification
from app.router.router import ModelRouter, RoutedFailure, RoutingError
from app.schemas.chat import ChatMessage
from app.schemas.documents import (
    AskMetadata,
    AskRequest,
    AskResponse,
    DocumentCitation,
    DocumentOut,
    DocumentPage,
    DocumentPages,
    DocumentPrivacy,
    ProcessingProgress,
    RetrievalInfo,
)
from app.services.privacy_service import PrivacyService
from app.services.response_privacy_service import ResponsePrivacyService

logger = logging.getLogger("agentvision.documents")

DOCUMENTS_TASK = TaskClassification("documents", "high", ("documents_endpoint",))
EXCERPT_CHARS = 300


def _adjacent(pages: list[Page]) -> list[bool]:
    """True where page i+1 directly follows page i in the PDF. A page without text is dropped by the extractor, so pages on
    either side of it are NOT neighbours and are not joined."""
    return [a.number is not None and b.number == a.number + 1 for a, b in zip(pages, pages[1:])]


def to_out(doc: DocumentRecord) -> DocumentOut:
    return DocumentOut(
        id=doc.id, filename=doc.filename, file_type=doc.file_type, size_bytes=doc.size_bytes,  # type: ignore[arg-type]
        page_count=doc.page_count, char_count=doc.char_count, status=doc.status, error_code=doc.error_code,  # type: ignore[arg-type]
        privacy=DocumentPrivacy(
            required_action=doc.privacy_required_action, decision=doc.privacy_decision, categories=doc.privacy_categories,  # type: ignore[arg-type]
        ),
        embedding_model=doc.embedding_model, chunk_count=doc.chunk_count,
        uploaded_at=doc.uploaded_at, processed_at=doc.processed_at,
        stage=doc.stage, progress=ProcessingProgress(done=doc.progress_done, total=doc.progress_total),
        ocr_pages=doc.doc_info.get("ocr_pages", []), failed_pages=doc.doc_info.get("failed_pages", []),
        metadata={k: v for k, v in doc.doc_info.items() if k in ("title", "author", "created", "width", "height")},
        usable=usable(doc),
    )


def usable(doc: DocumentRecord) -> bool:
    """Can be asked about: indexed, or fully reviewed with only the embedding step failed (keyword search is used then)."""
    if doc.status == "ready":
        return True
    return doc.status == "failed" and (doc.error_code or "").startswith("embedding_") and doc.privacy_decision != "none"


@dataclass
class DocumentContext:
    """The evidence for one question, plus how it was chosen."""

    passages: list[Passage]
    methods: dict[str, str]  # passage ref -> "native" | "ocr"
    selection: str  # pages | whole_document | similarity | keyword
    complete: bool  # False when only part of the documents is included
    sensitive: bool  # a document holds personal data the user chose to keep
    documents: list[dict]
    notes: list[str]


class _Job:
    def __init__(self, owner: str):
        self.owner = owner
        self.cancel = threading.Event()
        self.task: asyncio.Task | None = None
        self.progress: tuple[str, int, int] = ("uploaded", 0, 0)


class DocumentService:
    """Upload -> validate -> extract -> PRIVACY GATE -> (decision) -> chunk -> embed -> store.
    Ask -> input privacy -> authorise documents -> embed question -> owner-scoped vector search -> bounded, untrusted
    evidence -> routed generation -> response privacy -> citation checks.

    Document text never reaches the embedding provider or an LLM unless the ingestion privacy policy was satisfied
    (nothing found, explicit confirmation of warn-level findings, or redaction). There is no bypass."""

    def __init__(
        self,
        settings: Settings,
        privacy: PrivacyService,
        router: ModelRouter,
        response_privacy: ResponsePrivacyService,
        store: DocumentStore,
        embedder: EmbeddingProvider,
    ):
        self._s = settings
        self._privacy = privacy
        self._router = router
        self._response_privacy = response_privacy
        self.store = store
        self.embedder = embedder
        self._dims_ok = False
        self.ocr = TesseractEngine(settings.tesseract_cmd or None, settings.ocr_languages,
                                   settings.ocr_page_timeout_seconds, enabled=settings.ocr_enabled)
        self._jobs: dict[str, _Job] = {}
        self._slots = asyncio.Semaphore(settings.document_max_concurrent_jobs)

    @property
    def stale_after_seconds(self) -> int:
        """Lease expiry. Never below the worst-case time a healthy job can take, so a running job is never 'recovered'."""
        batches = -(-self._s.max_chunks_per_document // self._s.embedding_batch_size)
        worst_case = int(batches * (self._s.embedding_timeout_seconds + 5)) + 60
        return max(self._s.indexing_stale_seconds, worst_case)

    async def _recover(self, owner: str) -> None:
        """Fails (never deletes) this owner's documents whose indexing job died. Idempotent; safe under concurrency."""
        recovered = await self._db(self.store.recover_stale(owner, self.stale_after_seconds))
        for doc_id in recovered:
            logger.warning("recovered interrupted indexing doc=%s", doc_id)
            await self._event(owner, doc_id, "indexing_interrupted")

    async def _release(self, owner: str, doc: DocumentRecord, mark_failed: bool) -> None:
        """Best effort after an unexpected error: free the lease (and fail a half-created upload) so the user can retry."""
        try:
            if mark_failed:
                await self._fail(owner, doc, "indexing_interrupted")
            else:
                await self._db(self.store.update_document(owner, doc.id, indexing_started_at=None))
        except Exception:
            pass

    # ---- guards ---------------------------------------------------------------------------------------------

    def _require_database(self) -> None:
        if not self.store.is_configured():
            raise AppError(503, "documents_database_not_configured", "Documents need PostgreSQL with pgvector. Set DATABASE_URL in backend/.env.")

    def _require_embeddings(self) -> None:
        if not self.embedder.is_configured():
            raise AppError(503, "embedding_not_configured", "Document indexing needs an embedding provider. Set GEMINI_API_KEY in backend/.env.")

    async def _db(self, coro):
        try:
            return await coro
        except StoreNotMigrated:
            raise AppError(503, "documents_database_not_migrated",
                           "The document database needs a migration. Run: python -m app.db.migrate") from None
        except StoreUnavailable:
            raise AppError(503, "documents_database_unavailable", "The document database is unavailable. Try again later.") from None

    async def _check_dimensions(self) -> None:
        if self._dims_ok:
            return
        dims = await self._db(self.store.embedding_dimensions())
        if dims is None:
            raise AppError(503, "documents_database_not_migrated", "The document tables are missing. Run: python -m app.db.migrate")
        if dims != self._s.embedding_dimensions or self.embedder.dimensions != dims:
            raise AppError(
                503, "embedding_dimension_mismatch",
                f"EMBEDDING_DIMENSIONS ({self._s.embedding_dimensions}) does not match the database vector size ({dims}).",
            )
        self._dims_ok = True

    async def _get_owned(self, owner: str, document_id: str) -> DocumentRecord:
        doc = await self._db(self.store.get_document(owner, document_id))
        if doc is None:  # also the answer for documents owned by another scope: existence is not revealed
            raise AppError(404, "document_not_found", "Document not found.")
        return doc

    async def _audit_isolated(self, owner: str, passages: list[Passage], request_id: str) -> None:
        """Security log plus the document's content-free audit trail."""
        for item in report_isolated(passages, request_id):
            await self._event(owner, item["document_id"], "instruction_isolated",
                              {key: item[key] for key in ("page_number", "chunk", "sentences", "reasons")} | {"request_id": request_id})

    async def _event(self, owner: str, doc_id: str, event: str, details: dict | None = None) -> None:
        await self._db(self.store.add_event(owner, doc_id, event, details))

    # ---- privacy scanning of document text --------------------------------------------------------------------

    def _scan_pages(self, pages: list[Page]):
        """Per-page findings, plus one extra list holding each boundary-straddling value once (for the decision and counts)."""
        texts = [p.text for p in pages]
        straddling = [left for _, left, _ in self._privacy.boundary_hits(texts, _adjacent(pages))]
        return [self._privacy.findings(t) for t in texts] + [straddling]

    async def _scan(self, pages: list[Page]):
        try:
            return await asyncio.to_thread(self._scan_pages, pages)
        except Exception as exc:
            logger.error("document privacy scan failed: %s", type(exc).__name__)
            return None

    # ---- upload / review / index ------------------------------------------------------------------------------

    async def upload(self, owner: str, raw_filename: str | None, data: bytes, request_id: str,
                     background: bool = False) -> DocumentOut:
        """Reads, checks and indexes a file. With `background` the answer comes back at once with status "processing";
        poll the document for its stage and progress."""
        self._require_database()
        self._require_embeddings()  # never accept a document we cannot index
        await self._check_dimensions()
        if len(data) > self._s.document_max_upload_bytes:
            raise AppError(413, "document_too_large", f"Files are limited to {self._s.document_max_upload_bytes // (1024 * 1024)} MB.")
        try:
            file_type = detect_type(data, raw_filename)
        except DocumentError as exc:
            logger.info("document rejected request_id=%s code=%s", request_id, exc.code)
            raise AppError(exc.status_code, exc.code, exc.message) from None
        filename = sanitize_filename(raw_filename, file_type)
        if background:
            return await self._start_job(owner, filename, file_type, data, request_id)

        try:
            result = await self._read(data, file_type, _Job(owner))
        except DocumentError as exc:
            logger.info("document rejected request_id=%s code=%s", request_id, exc.code)
            raise AppError(exc.status_code, exc.code, exc.message) from None
        pages = result.pages
        doc = await self._db(self.store.create_document(owner, filename=filename, file_type=file_type, size_bytes=len(data), pages=pages))
        try:
            await self._db(self.store.update_document(owner, doc.id, doc_info=result.info, stage="indexing"))
            await self._event(owner, doc.id, "uploaded", {"file_type": file_type, "size_bytes": len(data), "pages": len(pages)})
            logger.info("document uploaded request_id=%s doc=%s type=%s bytes=%d pages=%d ocr_pages=%d", request_id, doc.id,
                        file_type, len(data), len(pages), len(result.info.get("ocr_pages", [])))
            return await self._review_and_index(owner, doc, pages, request_id)
        except Exception:
            await self._release(owner, doc, mark_failed=True)
            raise

    async def _read(self, data: bytes, file_type: str, job: _Job) -> Extraction:
        """Extraction in a worker thread, bounded in time and stoppable between (and during) OCR pages."""
        s = self._s
        needs_time = file_type in ("png", "jpg", "webp") or (file_type == "pdf" and self.ocr.available)
        limit = s.document_processing_timeout_seconds if needs_time else s.document_extraction_timeout_seconds

        def progress(stage: str, done: int, total: int) -> None:
            if total == 0:  # "now running OCR": keep the page counters
                done, total = job.progress[1], job.progress[2]
            job.progress = (stage, done, total)

        context = Context(
            max_pages=s.document_max_pages, max_chars=s.document_max_extracted_chars, ocr=self.ocr,
            ocr_max_pages=s.ocr_max_pages, ocr_dpi=s.ocr_dpi, max_image_pixels=s.document_max_image_pixels,
            deadline=time.monotonic() + limit, cancel=job.cancel, progress=progress,
        )
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(extract_document, data, file_type, min_chars=s.document_min_text_chars, context=context),
                timeout=limit,
            )
        except (asyncio.TimeoutError, TimeoutError):
            job.cancel.set()  # the thread stops at its next page (or kills the running OCR process)
            raise DocumentError(422, "document_extraction_timeout", "Extracting text took too long.") from None
        except asyncio.CancelledError:
            job.cancel.set()
            raise

    # ---- background jobs --------------------------------------------------------------------------------------------

    async def _start_job(self, owner: str, filename: str, file_type: str, data: bytes, request_id: str) -> DocumentOut:
        if sum(1 for j in self._jobs.values() if j.owner == owner) >= self._s.document_max_queued_jobs:
            raise AppError(429, "document_queue_full", "Too many documents are still being processed. Wait for one to finish.")
        doc = await self._db(self.store.create_document(owner, filename=filename, file_type=file_type, size_bytes=len(data), pages=[]))
        await self._db(self.store.update_document(owner, doc.id, stage="uploaded", page_count=None, char_count=None))
        await self._event(owner, doc.id, "uploaded", {"file_type": file_type, "size_bytes": len(data), "background": True})
        queued = to_out(await self._get_owned(owner, doc.id))
        job = self._jobs[doc.id] = _Job(owner)
        job.task = asyncio.create_task(self._process(job, doc, data, file_type, request_id))
        job.task.add_done_callback(lambda _: self._jobs.pop(doc.id, None))
        return queued

    async def _heartbeat(self, job: _Job, document_id: str) -> None:
        """Publishes progress and keeps the indexing lease fresh while the worker thread reads."""
        last, beat = None, time.monotonic()
        while True:
            await asyncio.sleep(0.4)
            if job.progress != last or time.monotonic() - beat > 30:
                last, beat = job.progress, time.monotonic()
                stage, done, total = last
                try:
                    await self.store.update_document(job.owner, document_id, stage=stage, progress_done=done,
                                                     progress_total=total, indexing_started_at=datetime.now(timezone.utc))
                except StoreUnavailable:
                    pass  # progress only; the job itself reports a real database failure

    async def _process(self, job: _Job, doc: DocumentRecord, data: bytes, file_type: str, request_id: str) -> None:
        owner = job.owner
        try:
            async with self._slots:
                await self._db(self.store.update_document(owner, doc.id, stage="validating"))
                job.progress = ("extracting", 0, 0)
                beat = asyncio.create_task(self._heartbeat(job, doc.id))
                try:
                    result = await self._read(data, file_type, job)
                finally:
                    beat.cancel()
                    await asyncio.gather(beat, return_exceptions=True)
                pages = result.pages
                await self._db(self.store.replace_pages(owner, doc.id, pages))
                done = len(pages)
                await self._db(self.store.update_document(
                    owner, doc.id, page_count=len(pages), char_count=sum(len(p.text) for p in pages), doc_info=result.info,
                    stage="indexing", progress_done=done, progress_total=done, indexing_started_at=datetime.now(timezone.utc)))
                logger.info("document read request_id=%s doc=%s pages=%d ocr_pages=%d failed_pages=%d", request_id, doc.id,
                            len(pages), len(result.info.get("ocr_pages", [])), len(result.info.get("failed_pages", [])))
                await self._review_and_index(owner, doc, pages, request_id)
        except (asyncio.CancelledError, Cancelled):
            await self._fail_quietly(owner, doc, "processing_cancelled", stage="cancelled")
        except DocumentError as exc:
            logger.info("document processing failed request_id=%s doc=%s code=%s", request_id, doc.id, exc.code)
            await self._fail_quietly(owner, doc, exc.code)
        except Exception as exc:  # type only: the message could carry document text
            logger.error("document processing crashed request_id=%s doc=%s: %s", request_id, doc.id, type(exc).__name__)
            await self._fail_quietly(owner, doc, "indexing_interrupted")

    async def _fail_quietly(self, owner: str, doc: DocumentRecord, code: str, stage: str = "failed") -> None:
        try:
            if await self.store.get_document(owner, doc.id) is not None:
                await self._fail(owner, doc, code, stage)
        except Exception as exc:  # the lease expires and recovery marks it failed
            logger.warning("could not record document failure doc=%s: %s", doc.id, type(exc).__name__)

    async def _stop_job(self, owner: str, document_id: str) -> bool:
        job = self._jobs.get(document_id)
        if job is None or job.owner != owner or job.task is None:
            return False
        job.cancel.set()
        job.task.cancel()
        await asyncio.wait({job.task})
        return True

    async def cancel(self, owner: str, document_id: str, request_id: str) -> DocumentOut:
        self._require_database()
        doc = await self._get_owned(owner, document_id)
        if not await self._stop_job(owner, doc.id):
            raise AppError(409, "document_not_processing", "This document is not being processed.")
        current = await self._get_owned(owner, document_id)
        if current.status == "processing":  # cancelled before the task ever ran
            await self._fail(owner, current, "processing_cancelled", "cancelled")
        logger.info("document processing cancelled request_id=%s doc=%s", request_id, doc.id)
        return to_out(await self._get_owned(owner, document_id))

    async def shutdown(self) -> None:
        jobs = [j for j in self._jobs.values() if j.task]
        for job in jobs:
            job.cancel.set()
            job.task.cancel()
        await asyncio.gather(*(j.task for j in jobs), return_exceptions=True)

    async def _review_and_index(self, owner: str, doc: DocumentRecord, pages: list[Page], request_id: str) -> DocumentOut:
        scans = await self._scan(pages)
        if scans is None:
            return await self._fail(owner, doc, "privacy_engine_unavailable")
        findings = [f for page in scans for f in page]
        if not findings:
            await self._db(self.store.update_document(owner, doc.id, privacy_decision="not_required"))
            return await self._index(owner, doc.id, pages, request_id)

        decision = PolicyEngine.strictest([f.action for f in findings])
        required = "confirm" if decision == "warn" else "redact"
        categories = dict(Counter(f.category for f in findings))
        await self._db(self.store.update_document(
            owner, doc.id, status="needs_review", privacy_required_action=required, privacy_categories=categories,
            indexing_started_at=None, stage="privacy_review",
        ))
        await self._event(owner, doc.id, "privacy_review_required", {"decision": decision, "required_action": required, "categories": categories})
        logger.info("document needs privacy review request_id=%s doc=%s required=%s categories=%s", request_id, doc.id, required, categories)
        return to_out(await self._get_owned(owner, doc.id))

    async def decide(self, owner: str, document_id: str, decision: str, request_id: str) -> DocumentOut:
        self._require_database()
        self._require_embeddings()
        await self._check_dimensions()
        doc = await self._get_owned(owner, document_id)
        if doc.status != "needs_review":
            raise AppError(409, "document_not_awaiting_review", "This document is not waiting for a privacy decision.")
        if decision == "confirm" and doc.privacy_required_action != "confirm":
            raise AppError(422, "privacy_decision_not_allowed", "This document contains information that must be redacted before it can be indexed.")

        if not await self._db(self.store.claim_indexing(owner, doc.id, self.stale_after_seconds)):
            raise AppError(409, "document_indexing_in_progress", "This document is already being indexed. Wait a moment and refresh.")
        try:
            return await self._decide_claimed(owner, doc, decision, request_id)
        except Exception:
            await self._release(owner, doc, mark_failed=False)
            raise

    async def _decide_claimed(self, owner: str, doc: DocumentRecord, decision: str, request_id: str) -> DocumentOut:
        pages = await self._db(self.store.get_pages(owner, doc.id))
        now = datetime.now(timezone.utc)
        if decision == "redact":
            def redact_all() -> tuple[list[Page], bool]:
                texts, clean = self._privacy.redact_sequence([p.text for p in pages], _adjacent(pages))  # clean = verified on the exact output
                return [replace(p, text=t) for p, t in zip(pages, texts)], clean

            try:
                pages, clean = await asyncio.to_thread(redact_all)
            except Exception as exc:
                logger.error("document redaction failed: %s", type(exc).__name__)
                return await self._fail(owner, doc, "privacy_engine_unavailable")
            if not clean:
                return await self._fail(owner, doc, "redaction_incomplete")
            await self._db(self.store.replace_pages(owner, doc.id, pages))  # the unredacted text is not kept
            # File metadata (title, author) was not part of the redaction, so it is dropped.
            current = await self._get_owned(owner, doc.id)
            info = {k: v for k, v in current.doc_info.items() if k not in ("title", "author")}
            await self._db(self.store.update_document(owner, doc.id, doc_info=info))
            await self._db(self.store.update_document(owner, doc.id, privacy_decision="redacted", privacy_decided_at=now))
        else:
            await self._db(self.store.update_document(owner, doc.id, privacy_decision="confirmed", privacy_decided_at=now))
        await self._event(owner, doc.id, f"privacy_{'redacted' if decision == 'redact' else 'confirmed'}", {"categories": doc.privacy_categories})
        logger.info("document privacy decision request_id=%s doc=%s decision=%s", request_id, doc.id, decision)
        return await self._index(owner, doc.id, pages, request_id)

    async def reindex(self, owner: str, document_id: str, request_id: str) -> DocumentOut:
        self._require_database()
        self._require_embeddings()
        await self._check_dimensions()
        await self._recover(owner)  # so a retry right after a crash works even if the list was never reloaded
        doc = await self._get_owned(owner, document_id)
        if doc.status not in ("failed", "ready") or doc.privacy_decision == "none":
            raise AppError(409, "document_not_reindexable", "Only indexed or failed documents whose privacy review is complete can be re-indexed.")
        if not await self._db(self.store.claim_indexing(owner, doc.id, self.stale_after_seconds)):
            raise AppError(409, "document_indexing_in_progress", "This document is already being indexed. Wait a moment and refresh.")
        try:
            pages = await self._db(self.store.get_pages(owner, doc.id))
            return await self._index(owner, doc.id, pages, request_id)
        except Exception:
            await self._release(owner, doc, mark_failed=False)
            raise

    async def _fail(self, owner: str, doc: DocumentRecord, code: str, stage: str = "failed") -> DocumentOut:
        await self._db(self.store.update_document(owner, doc.id, status="failed", error_code=code, stage=stage, processed_at=datetime.now(timezone.utc), indexing_started_at=None))
        await self._event(owner, doc.id, "failed", {"code": code})
        return to_out(await self._get_owned(owner, doc.id))

    async def _index(self, owner: str, document_id: str, pages: list[Page], request_id: str) -> DocumentOut:
        doc = await self._get_owned(owner, document_id)
        chunks = chunk_pages(pages, self._s.chunk_size_chars, self._s.chunk_overlap_chars)
        if not chunks:
            return await self._fail(owner, doc, "document_no_text")
        if len(chunks) > self._s.max_chunks_per_document:
            return await self._fail(owner, doc, "document_too_many_chunks")
        start = time.perf_counter()
        try:
            vectors = await self.embedder.embed([c.text for c in chunks], "document")
        except EmbeddingError as exc:
            logger.info("document embedding failed request_id=%s doc=%s code=%s", request_id, doc.id, exc.code)
            return await self._fail(owner, doc, exc.code)
        if len(vectors) != len(chunks) or any(len(v) != self._s.embedding_dimensions for v in vectors):
            return await self._fail(owner, doc, "embedding_dimension_mismatch")
        try:
            stored = await self._db(self.store.store_chunks(owner, doc.id, chunks, vectors, self.embedder.model, self.embedder.dimensions))
        except AppError as exc:
            # The write was rolled back. Without this the document would stay 'processing' forever (no retry possible).
            if exc.code == "documents_database_unavailable":
                try:
                    return await self._fail(owner, doc, "documents_database_unavailable")
                except AppError:
                    pass  # the database is really down: report the original error
            raise
        await self._db(self.store.update_document(owner, doc.id, stage="ready"))
        stored.stage = "ready"
        await self._event(owner, doc.id, "indexed", {"chunks": len(chunks), "embedding_model": self.embedder.model})
        logger.info("document indexed request_id=%s doc=%s chunks=%d embed_ms=%d", request_id, doc.id, len(chunks), int((time.perf_counter() - start) * 1000))
        return to_out(stored)

    # ---- read / delete -------------------------------------------------------------------------------------------

    async def readiness(self) -> str:
        """'not_configured' | 'ok' | 'not_migrated' | 'unavailable'. One cheap probe; no provider call, no content."""
        if not self.store.is_configured():
            return "not_configured"
        return await self.store.ping()

    async def list(self, owner: str) -> list[DocumentOut]:
        self._require_database()
        await self._recover(owner)
        return [to_out(d) for d in await self._db(self.store.list_documents(owner))]

    async def get(self, owner: str, document_id: str) -> DocumentOut:
        self._require_database()
        await self._recover(owner)
        return to_out(await self._get_owned(owner, document_id))

    async def pages(self, owner: str, document_id: str, offset: int = 0, limit: int = 50) -> DocumentPages:
        self._require_database()
        doc = await self._get_owned(owner, document_id)
        pages = await self._db(self.store.get_pages(owner, doc.id))
        return DocumentPages(
            document_id=doc.id, filename=doc.filename, total=len(pages), offset=offset,
            pages=[DocumentPage(page_number=p.number, method=p.method, confidence=p.confidence,  # type: ignore[arg-type]
                                error_code=p.error_code, text=p.text) for p in pages[offset:offset + limit]],
        )

    async def text(self, owner: str, document_id: str) -> tuple[str, str]:
        """(filename, all extracted text with page markers)."""
        self._require_database()
        doc = await self._get_owned(owner, document_id)
        pages = await self._db(self.store.get_pages(owner, doc.id))
        parts = [p.text if p.number is None else f"--- Page {p.number} ---\n{p.text}" for p in pages]
        return doc.filename, "\n\n".join(parts)

    async def delete(self, owner: str, document_id: str, request_id: str) -> None:
        self._require_database()
        await self._stop_job(owner, document_id)
        if not await self._db(self.store.delete_document(owner, document_id)):
            raise AppError(404, "document_not_found", "Document not found.")
        try:
            await self._event(owner, document_id, "deleted")
        except AppError:
            # The document is already gone; failing the request now would make the user think the delete did not happen.
            logger.warning("audit event for deleted document could not be written doc=%s", document_id)
        logger.info("document deleted request_id=%s doc=%s", request_id, document_id)

    # ---- evidence selection ---------------------------------------------------------------------------------------

    async def _owned_usable(self, owner: str, document_ids: list[str]) -> list[DocumentRecord]:
        docs = [await self._db(self.store.get_document(owner, d)) for d in document_ids]
        missing = [d for d, doc in zip(document_ids, docs) if doc is None]
        if missing:
            raise AppError(404, "document_not_found", "One or more documents were not found.", {"missing_ids": missing})
        not_ready = {d.id: d.status for d in docs if not usable(d)}
        if not_ready:
            raise AppError(409, "document_not_ready", "One or more documents are not indexed yet.", {"statuses": not_ready})
        return docs  # type: ignore[return-value]

    async def _stored_chunks(self, owner: str, docs: list[DocumentRecord]):
        """Per document: its chunks, and how each page was read."""
        chunks, methods = [], {}
        for doc in docs:
            pages = await self._db(self.store.get_pages(owner, doc.id))
            chunks.append(select.chunks_of(doc, pages, self._s.chunk_size_chars, self._s.chunk_overlap_chars))
            methods.update({(doc.id, number): method for number, method in select.method_of(pages).items()})
        return chunks, methods

    async def _by_pages_or_whole(self, owner: str, docs: list[DocumentRecord], question: str):
        """(chunks, selection, complete, notes, methods), or None when the question calls for a search instead."""
        numbers = select.page_numbers(question)
        if not numbers and not select.wants_whole_document(question):
            return None
        per_document, methods = await self._stored_chunks(owner, docs)
        budget = self._s.document_context_chars
        if numbers:
            wanted = [[c for c in chunks if c.page_number in numbers] for chunks in per_document]
            if any(wanted):
                chunks, complete = select.spread([w for w in wanted if w], budget)
                return chunks, "pages", complete, [], methods
            if any(c.page_number is not None for chunks in per_document for c in chunks):
                names = ", ".join(str(n) for n in numbers)
                note = f"There is no readable text for page {names} in the attached documents."
                return [], "pages", False, [note], methods
        chunks, complete = select.spread(per_document, budget)
        return chunks, "whole_document", complete, [], methods

    async def context(self, owner: str | None, document_ids: list[str], question: str, request_id: str) -> DocumentContext:
        """Evidence for the agent workflow. The question must already have passed the input privacy gate."""
        self._require_database()
        if not owner:
            raise AppError(401, "document_scope_required", "Document questions need a signed-in user or a document scope.")
        docs = await self._owned_usable(owner, list(dict.fromkeys(document_ids)))
        chosen = await self._by_pages_or_whole(owner, docs, question)
        if chosen is None:
            chosen = await self._search_or_keyword(owner, docs, question)
        chunks, selection, complete, notes, methods = chosen
        passages = make_passages(chunks, self._s.document_context_chars)
        if len(passages) < len(chunks):
            complete = False
        if not passages:
            raise AppError(404, "documents_insufficient_evidence",
                           notes[0] if notes else "The attached documents do not contain information relevant to this question.")
        await self._audit_isolated(owner, passages, request_id)
        logger.info("document context request_id=%s docs=%d selection=%s passages=%d complete=%s",
                    request_id, len(docs), selection, len(passages), complete)
        return DocumentContext(
            passages=passages,
            methods={p.ref: methods.get((p.chunk.document_id, p.chunk.page_number), "native") for p in passages},
            selection=selection, complete=complete, notes=notes,
            sensitive=any(d.privacy_decision == "confirmed" for d in docs),
            documents=[{"id": d.id, "filename": d.filename, "page_count": d.page_count} for d in docs],
        )

    async def _search_or_keyword(self, owner: str, docs: list[DocumentRecord], question: str):
        top_k = self._s.rag_top_k
        searchable = all(d.status == "ready" for d in docs) and self.embedder.is_configured()
        if searchable:
            try:
                await self._check_dimensions()
                [vector] = await self.embedder.embed([question], "query")
                found = await self._db(self.store.search(owner, [d.id for d in docs], vector, top_k * 3))
                relevant, _ = dedupe([c for c in found if c.similarity >= self._s.rag_min_similarity])
                if relevant:
                    _, methods = await self._stored_chunks(owner, docs)
                    return relevant[:top_k], "similarity", False, [], methods
            except EmbeddingError as exc:
                logger.info("query embedding unavailable (%s); ranking by words", exc.code)
                searchable = False
        per_document, methods = await self._stored_chunks(owner, docs)
        if select.total_chars(per_document) <= self._s.document_context_chars:
            # Small enough to read in full: better than guessing which part matters.
            return [c for chunks in per_document for c in chunks], "whole_document", True, [], methods
        if searchable:
            return [], "similarity", False, [], methods
        ranked = select.lexical(question, [c for chunks in per_document for c in chunks], top_k)
        return ranked, "keyword", False, [], methods

    # ---- ask ----------------------------------------------------------------------------------------------------

    async def ask(self, owner: str, req: AskRequest, request_id: str) -> AskResponse:
        question = req.question.strip()
        if not question:
            raise AppError(422, "empty_message", "The question is empty.")
        if len(question) > self._s.max_message_chars:
            raise AppError(422, "message_too_long", f"Questions are limited to {self._s.max_message_chars} characters.")
        if req.model and req.routing_policy not in (None, "manual"):
            raise AppError(422, "conflicting_routing", "'model' can only be combined with routing_policy 'manual'.")
        ids = list(dict.fromkeys(req.document_ids))
        self._require_database()
        self._require_embeddings()

        # 1. Input privacy gate on the question, before any embedding call or retrieval.
        privacy = await self._privacy.enforce([ChatMessage(role="user", content=question)], req.privacy_ack, request_id)
        await self._check_dimensions()

        # 2. Every requested document must belong to this scope and be indexed.
        docs = await self._owned_usable(owner, ids)

        # 3. Route plan before spending an embedding call.
        policy = "manual" if (req.model and req.routing_policy is None) else req.routing_policy
        sensitive = privacy.decision == "warn" or any(d.privacy_decision == "confirmed" for d in docs)
        try:
            plan = self._router.plan(DOCUMENTS_TASK, policy, req.provider, req.model, sensitive=sensitive)
        except RoutingError as exc:
            raise AppError(exc.status_code, exc.code, exc.message, exc.details) from None

        # 4. Evidence: named pages or the whole document when asked for; otherwise search ONLY this owner's documents.
        top_k = min(req.top_k or self._s.rag_top_k, self._s.rag_top_k)
        chosen = await self._by_pages_or_whole(owner, docs, question)
        candidates: list[RetrievedChunk] = []
        relevant: list[RetrievedChunk] = []
        dropped = 0
        budget = self._s.rag_max_context_chars
        if chosen is not None:
            unique, selection, _, _, methods = chosen
            candidates = relevant = unique
            budget = self._s.document_context_chars
        else:
            selection = "similarity"
            try:
                if any(d.status != "ready" for d in docs):
                    raise EmbeddingError(502, "embedding_failed", "A document could not be indexed.")
                [qvec] = await self.embedder.embed([question], "query")
            except EmbeddingError as exc:
                # Without embeddings, rank by words, but only if another provider could then write the answer.
                if not any(c.provider != "gemini" for c in plan.ordered):
                    if any(d.status != "ready" for d in docs):
                        raise AppError(409, "document_not_ready",
                                       "A document is not indexed yet. Re-index it, then ask again.") from None
                    raise AppError(exc.status_code, exc.code, exc.message) from None
                per_document, methods = await self._stored_chunks(owner, docs)
                unique = select.lexical(question, [c for chunks in per_document for c in chunks], top_k)
                candidates = relevant = unique
                selection = "keyword"
            else:
                candidates = await self._db(self.store.search(owner, ids, qvec, top_k * 3))
                relevant = [c for c in candidates if c.similarity >= self._s.rag_min_similarity]
                unique, dropped = dedupe(relevant)
                unique = unique[:top_k]
                _, methods = await self._stored_chunks(owner, docs)
        passages = make_passages(unique, budget)
        await self._audit_isolated(owner, passages, request_id)
        retrieval = RetrievalInfo(
            embedding_model=self.embedder.model, top_k=top_k, candidates=len(candidates),
            below_threshold=len(candidates) - len(relevant), deduplicated=dropped, used=len(passages),
            min_similarity=self._s.rag_min_similarity, selection=selection,  # type: ignore[arg-type]
            best_similarity=round(max((c.similarity for c in candidates), default=0.0), 4)
            if candidates and selection == "similarity" else None,
            context_chars=sum(len(p.text) for p in passages), flagged_passages=sum(1 for p in passages if p.flagged),
        )
        logger.info(
            "documents retrieval request_id=%s docs=%d selection=%s candidates=%d below=%d dedup=%d used=%d chars=%d",
            request_id, len(ids), selection, retrieval.candidates, retrieval.below_threshold, dropped, retrieval.used, retrieval.context_chars,
        )
        if not passages:
            # No relevant evidence: do NOT let the model answer from general knowledge.
            logger.info(
                "documents insufficient evidence request_id=%s best_similarity=%s min_similarity=%s",
                request_id, retrieval.best_similarity, retrieval.min_similarity,
            )
            raise AppError(
                404, "documents_insufficient_evidence",
                "The selected documents do not contain passages relevant enough to answer this question.",
                {"retrieval": retrieval.model_dump()},
            )

        # 5. One routed generation with instructions separate from the untrusted passages.
        messages = [ChatMessage(role="user", content=build_user_message(question, passages))]
        start = time.perf_counter()
        try:
            outcome = await self._router.execute(plan, messages, request_id, system=SYSTEM_INSTRUCTION)
        except RoutedFailure as failure:
            raise AppError(
                failure.error.status_code, failure.error.code, failure.error.message,
                {"retrieval": retrieval.model_dump(),
                 "routing": {"task_type": "documents", "routing_policy": plan.policy,
                             "attempts": [a.model_dump() for a in failure.attempts]}},
            ) from None
        latency_ms = int((time.perf_counter() - start) * 1000)
        info = outcome.info()

        # 6. Response privacy on the answer.
        try:
            answer, response_privacy = await self._response_privacy.process(outcome.result.text, request_id)
        except AppError as exc:
            exc.details = {
                **(exc.details if isinstance(exc.details, dict) else {}),
                "retrieval": retrieval.model_dump(),
                "routing": {"task_type": "documents", "routing_policy": plan.policy, "selected_provider": info.selected_provider,
                            "selected_model": info.selected_model, "attempts": [a.model_dump() for a in info.attempts]},
            }
            raise

        # 7. Citations must point at retrieved passages; excerpts go through the response policy too.
        cites = check_citations(answer, passages)
        excerpts = await asyncio.to_thread(lambda: [self._response_privacy.scan_fragment(p.text[:EXCERPT_CHARS]) for p in passages])
        logger.info(
            "documents answer request_id=%s status=%s cited=%d invalid_removed=%d links_removed=%d response_privacy=%s",
            request_id, cites.evidence_status, len(cites.cited_refs), cites.invalid_citations_removed,
            cites.unverified_links_removed, response_privacy.status,
        )
        return AskResponse(
            answer=cites.text,
            evidence_status=cites.evidence_status,  # type: ignore[arg-type]
            passages=[
                DocumentCitation(
                    ref=p.ref, document_id=p.chunk.document_id, filename=p.chunk.filename, chunk_id=p.chunk.chunk_id,
                    chunk_index=p.chunk.chunk_index, page_number=p.chunk.page_number, similarity=round(p.chunk.similarity, 4),
                    excerpt=excerpt, flags=["possible_prompt_injection"] if p.flagged else [], cited=p.ref in cites.cited_refs,
                    extraction_method=methods.get((p.chunk.document_id, p.chunk.page_number), "native"),
                )
                for p, excerpt in zip(passages, excerpts)
            ],
            invalid_citations_removed=cites.invalid_citations_removed,
            unverified_links_removed=cites.unverified_links_removed,
            metadata=AskMetadata(
                request_id=request_id, provider=info.selected_provider, model=outcome.result.model, latency_ms=latency_ms,
                usage=outcome.result.usage, privacy=privacy, prompt_source=req.prompt_source, routing=info,
                response_privacy=response_privacy, retrieval=retrieval,
            ),
        )
