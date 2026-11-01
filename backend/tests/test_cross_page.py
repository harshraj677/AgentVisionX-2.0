"""Sensitive values split across adjacent PDF pages (Phase 3.6). Synthetic PDFs only; the real engine and policy run; Gemini and
the embedding service are recording fakes, so these tests show what the app would SEND, not how real Gemini behaves.

Design under test: pages are never merged. For each pair of ADJACENT pages (consecutive PDF page numbers) a small window
(tail of page N + "\\n" + head of page N+1) is scanned, only findings that really straddle the boundary are kept, and each is
mapped back to a span on each page, so redaction edits the original page text at the right offsets.
"""
import pytest

from app.core.config import Settings
from app.main import shared_detector
from app.services.privacy_service import PrivacyService
from tests.doc_fakes import make_pdf
from tests.test_documents_api import SCOPE_A, build, upload

FILLER_1 = "Contact sheet page one. The registered identifier begins "
FILLER_2 = " and the sheet continues with ordinary synthetic text about the loading dock and parking."


@pytest.fixture(scope="module")
def svc():
    settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None)
    return PrivacyService(settings, shared_detector(settings.privacy_min_score))


def pdf(client, pages):
    return upload(client, make_pdf(pages), "sheet.pdf", mime="application/pdf").json()


def decide(client, doc, decision):
    return client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": decision}, headers={"X-Document-Scope": SCOPE_A})


# ---- unit: offset mapping ---------------------------------------------------------------------------------------------------
def test_boundary_hit_maps_back_to_both_pages(svc):
    left, right = "ref: 2345 6789", "0123 end of page"
    hits = svc.boundary_hits([left, right], [True])
    assert len(hits) == 1
    index, l, r = hits[0]
    assert index == 0 and l.category == r.category == "IN_AADHAAR" and l.action == r.action == "block"
    assert (l.start, l.end) == (5, len(left)) and (r.start, r.end) == (0, 4)
    assert left[l.start:l.end] == "2345 6789" and right[r.start:r.end] == "0123"


def test_non_adjacent_pages_are_never_joined(svc):
    assert svc.boundary_hits(["ref: 2345 6789", "0123 end"], [False]) == []


def test_long_pages_only_use_a_window_and_offsets_stay_page_local(svc):
    left = ("lorem ipsum " * 100) + "id 2345 6789"
    right = "0123 " + ("dolor sit " * 100)
    ((_, l, r),) = svc.boundary_hits([left, right], [True])
    assert left[l.start:l.end] == "2345 6789" and right[r.start:r.end] == "0123"


def test_a_token_cut_by_the_window_edge_cannot_create_a_match(svc):
    """The window starts at a whitespace boundary: a long digit run is never sliced into a shorter, matching one."""
    left = "x" * 50 + " " + "2" * 300 + " tail"
    assert svc.boundary_hits([left, "0123 456 more text"], [True]) == []


def test_redact_sequence_edits_each_page_at_its_own_offsets_and_rescans_clean(svc):
    out, clean = svc.redact_sequence(["ref: 2345 6789", "0123 end of page"], [True])
    assert out == ["ref: [IN_AADHAAR]", "[IN_AADHAAR] end of page"] and clean is True


def test_single_page_findings_are_not_double_counted_as_boundary_hits(svc):
    assert svc.boundary_hits(["intro text", "id 2345 6789 0123 end"], [True]) == []
    assert svc.boundary_hits(["id 2345 6789 0123", "next page"], [True]) == []


# ---- documents: positive ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("page1, page2", [
    (FILLER_1 + "2345 6789", "0123" + FILLER_2),
    (FILLER_1 + "2345-6789", "0123" + FILLER_2),
    ("Identifier follows on the next line\n2345 6789", "0123\n" + FILLER_2),   # value starts on the last line / ends on the first
    ("2345 6789", "0123 " + FILLER_2 + " padding to give the document enough text to index properly."),
])
def test_value_split_across_two_pages_stops_for_review_and_nothing_is_embedded(page1, page2):
    client, store, embedder, provider = build()
    doc = pdf(client, [page1, page2])
    assert doc["status"] == "needs_review" and doc["privacy"]["required_action"] == "redact"
    assert doc["privacy"]["categories"] == {"IN_AADHAAR": 1}      # one value = one finding, not one per page
    assert embedder.calls == []                                    # nothing embedded before the decision
    assert decide(client, doc, "confirm").status_code == 422 and embedder.calls == []


def test_redacting_a_split_value_removes_both_halves_from_stored_pages_and_embeddings():
    client, store, embedder, provider = build()
    doc = pdf(client, [FILLER_1 + "2345 6789", "0123" + FILLER_2])
    done = decide(client, doc, "redact").json()
    assert done["status"] == "ready"
    p1, p2 = [p.text for p in store.pages[doc["id"]]]
    assert p1 == FILLER_1 + "[IN_AADHAAR]" and p2 == "[IN_AADHAAR]" + FILLER_2   # the rest of each page is untouched
    sent = "\n".join(embedder.texts("document"))
    for fragment in ("2345", "6789", "0123"):
        assert fragment not in sent and fragment not in p1 + p2
    assert "[IN_AADHAAR]" in sent


def test_value_split_between_the_second_and_third_page_is_found():
    client, store, embedder, provider = build()
    doc = pdf(client, ["Page one has only ordinary synthetic text about the office kitchen.",
                       FILLER_1 + "2345 6789", "0123" + FILLER_2])
    assert doc["status"] == "needs_review" and doc["privacy"]["categories"] == {"IN_AADHAAR": 1}
    assert decide(client, doc, "redact").json()["status"] == "ready"
    assert "2345" not in "\n".join(embedder.texts("document"))


def test_phone_number_split_across_pages_must_be_redacted_before_indexing():
    client, store, embedder, provider = build()
    doc = pdf(client, ["Call the facilities desk on 98765", "43210 for any parking questions and similar synthetic text."])
    assert doc["status"] == "needs_review" and doc["privacy"]["required_action"] == "redact"
    assert doc["privacy"]["categories"] == {"PHONE_NUMBER": 1}
    assert decide(client, doc, "redact").json()["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "98765" not in sent and "43210" not in sent


def test_two_separate_split_values_on_three_pages_are_both_redacted():
    client, store, embedder, provider = build()
    doc = pdf(client, [FILLER_1 + "2345 6789", "0123 and later again 3456 7890", "1234" + FILLER_2])
    assert doc["privacy"]["categories"] == {"IN_AADHAAR": 2}
    assert decide(client, doc, "redact").json()["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert not any(f in sent for f in ("2345", "6789", "0123", "3456", "7890", "1234"))


# ---- documents: negative / unchanged --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("page1, page2", [
    ("The invoice total this month came to 1,234", "567 rupees across all synthetic departments and the usual overheads."),
    ("The pin code of the office is 4110", "01 and the meeting is at 10:30 in room four of the building."),
    ("Only two groups of digits end this page 1234 5678", "and the next page starts with words, not digits, as ordinary text does."),
    ("Version history for this synthetic handbook is listed below ref 2345", "Overview of the leave policy and the remote work policy follows here."),
    ("Total cost was 12 05", "2026 was a good year for the synthetic company and its synthetic employees."),
])
def test_benign_numbers_and_unrelated_page_boundaries_create_no_match(page1, page2):
    client, store, embedder, provider = build()
    doc = pdf(client, [page1, page2])
    assert doc["status"] == "ready" and doc["privacy"]["decision"] == "not_required", doc["privacy"]
    assert embedder.calls != []                                   # indexing went ahead untouched


def test_a_complete_value_inside_one_page_is_reported_once_and_unchanged():
    client, store, embedder, provider = build()
    doc = pdf(client, ["Ordinary first page text about the synthetic office kitchen cleaning rota.",
                       "The identifier is 2345 6789 0123 and nothing else matters on this page."])
    assert doc["privacy"]["categories"] == {"IN_AADHAAR": 1}
    done = decide(client, doc, "redact").json()
    assert done["status"] == "ready"
    assert [p.text for p in store.pages[doc["id"]]][0].startswith("Ordinary first page")


def test_pages_separated_by_a_blank_page_are_not_treated_as_adjacent():
    """A page without text is dropped by the extractor; page 1 and 3 are not neighbours, so they are not joined (documented gap)."""
    client, store, embedder, provider = build()
    doc = pdf(client, [FILLER_1 + "2345 6789", "", "0123" + FILLER_2])
    assert doc["status"] == "ready" and doc["privacy"]["decision"] == "not_required"


def test_txt_documents_are_unaffected():
    client, store, embedder, provider = build()
    text = ("The registered identifier is 2345 6789 0123 in this plain text synthetic note, "
            "with enough ordinary text around it for indexing.").encode()
    doc = upload(client, text).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["categories"] == {"IN_AADHAAR": 1}


def test_scanner_failure_on_a_multi_page_document_fails_closed(monkeypatch):
    client, store, embedder, provider = build()
    monkeypatch.setattr(client.app.state.privacy.detector, "detect", lambda text: (_ for _ in ()).throw(RuntimeError("boom")))
    doc = pdf(client, [FILLER_1 + "2345 6789", "0123" + FILLER_2])
    assert doc["status"] == "failed" and doc["error_code"] == "privacy_engine_unavailable" and embedder.calls == []


def test_boundary_scan_failure_alone_also_fails_closed(monkeypatch):
    """Page scans succeed; only the boundary window fails. The document must not be indexed."""
    client, store, embedder, provider = build()
    detector = client.app.state.privacy.detector
    real = detector.detect

    def flaky(text):
        if "\n" in text and "2345 6789" in text and "0123" in text:  # only the joined window contains both halves
            raise RuntimeError("boom")
        return real(text)

    monkeypatch.setattr(detector, "detect", flaky)
    doc = pdf(client, [FILLER_1 + "2345 6789", "0123" + FILLER_2])
    assert doc["status"] == "failed" and doc["error_code"] == "privacy_engine_unavailable" and embedder.calls == []
