"""Bank-account candidate detection, category IN_BANK_ACCOUNT (Phase 3.5B). Synthetic values only; the real engine, real policy
and real redaction run; Gemini and the embedding service are recording fakes.

IMPORTANT: this is PATTERN detection. A banking label followed by 9-18 digits is flagged as a POSSIBLE bank account number for
the user to redact or edit. Nothing here checks that the number is a real account, belongs to anyone, or is well formed for any
bank (no checksum exists for Indian account numbers). Policy: input = block, reply = redact (same as US_BANK_NUMBER).
"""
import logging

import pytest

from app.core.config import Settings
from app.main import shared_detector
from app.privacy.detector import ENTITIES
from app.privacy.policy import DEFAULT_POLICY
from app.privacy.response_policy import DEFAULT_RESPONSE_POLICY
from app.services.privacy_service import PrivacyService
from app.services.response_privacy_service import ResponsePrivacyService
from tests.conftest import OK_RESULT, FakeProvider
from tests.test_documents_api import SCOPE_A, build, upload

ACCOUNT = "12345678901"          # 11 digits, synthetic
ACCOUNT_LONG = "50100123456789"  # 14 digits, synthetic (happens to pass a card checksum)


@pytest.fixture(scope="module")
def svc():
    settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None)
    return PrivacyService(settings, shared_detector(settings.privacy_min_score))


def scan(svc, text):
    return PrivacyService._response(svc.findings(text))


# ---- policy tables --------------------------------------------------------------------------------------------------------
def test_every_scanned_category_has_an_explicit_policy_entry_in_both_tables():
    """A category missing from a table silently falls back to the default action (warn). Guard against that."""
    assert not [c for c in ENTITIES if c not in DEFAULT_POLICY], "input policy"
    assert not [c for c in ENTITIES if c not in DEFAULT_RESPONSE_POLICY], "response policy"


def test_bank_account_policy_matches_us_bank_number():
    assert DEFAULT_POLICY["IN_BANK_ACCOUNT"] == DEFAULT_POLICY["US_BANK_NUMBER"] == "block"
    assert DEFAULT_RESPONSE_POLICY["IN_BANK_ACCOUNT"] == DEFAULT_RESPONSE_POLICY["US_BANK_NUMBER"] == "redact"


# ---- detection ------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    f"a/c no {ACCOUNT}",
    f"A/C {ACCOUNT}",
    f"A/C 1234567890 IFSC HDFC0001234",
    "A/C No: 9876543210",                        # 10 digits that look like a mobile number: the label decides
    f"acct {ACCOUNT}",
    f"Acct. no. {ACCOUNT}",
    f"account {ACCOUNT}",
    f"account number {ACCOUNT}",
    f"account number: {ACCOUNT}",
    f"Account No.: {ACCOUNT}",
    f"account no - {ACCOUNT}",
    f"my account number is {ACCOUNT}",
    f"my a/c is {ACCOUNT}",
    f"ACCOUNT   NUMBER   {ACCOUNT}",
    f"savings account number {ACCOUNT}",
    f"account #{ACCOUNT}",
    "account number 123456789",                   # 9 digits: the shortest accepted
    "account number 123456789012345678",          # 18 digits: the longest accepted
    f"transfer to a/c no {ACCOUNT}.",
    f'a/c no "{ACCOUNT}"'.replace('"', ""),
])
def test_labelled_account_number_candidate_is_blocked(svc, text):
    result = scan(svc, text)
    assert "IN_BANK_ACCOUNT" in result.categories and result.decision == "block", result.categories


def test_ifsc_next_to_an_account_number_is_still_reported_and_the_phone_shape_is_absorbed(svc):
    result = scan(svc, "A/C 1234567890 IFSC HDFC0001234")
    assert result.categories == {"IN_BANK_ACCOUNT": 1, "IFSC_CODE": 1} and result.decision == "block"


def test_bank_account_number_that_passes_a_card_checksum_is_still_blocked(svc):
    result = scan(svc, f"bank account number: {ACCOUNT_LONG}")
    assert result.decision == "block"               # the finding may be named CREDIT_CARD (checksum coincidence): both block


def test_repeated_occurrences_are_all_found(svc):
    assert scan(svc, f"a/c {ACCOUNT} and again account no: 987654321098").categories["IN_BANK_ACCOUNT"] == 2


# ---- not newly classified as a bank account -------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "tracking number 123456789012",
    f"ref no {ACCOUNT}",
    f"invoice {ACCOUNT}",
    "order id 1234567890123",
    f"order number {ACCOUNT}",
    "call 919876543210",
    "call 9876543210",
    f"phone {ACCOUNT}",
    "234567890123",
    "account number 12345678",                    # 8 digits: below the Indian minimum (US_BANK_NUMBER still handles it)
    "a/c no 12345",
    "a/c no 123",
    "account number 1234567890123456789",         # 19 digits
    "account manager 12 people",
    "account balance 1234567890",                 # 'balance' is not a label
    "account 1234567890.50",                      # decimal amount
    "a/c no 1234567890,50",
    f"a/c no\n{ACCOUNT}",                         # label and value on different lines
    "account number is required",
    "the account was closed in 2021",
    f"bank_account {ACCOUNT}",                    # identifier-style name, not a prose label
    f"discount {ACCOUNT}",                        # 'count' inside another word
    f"{ACCOUNT} is my a/c",                       # value before label: not handled (known gap)
])
def test_unlabelled_or_malformed_numbers_are_not_classified_as_bank_accounts(svc, text):
    assert "IN_BANK_ACCOUNT" not in scan(svc, text).categories


def test_bare_digit_runs_without_a_label_are_untouched(svc):
    for text in ("tracking number 123456789012", "order id 1234567890123", "234567890123"):
        result = scan(svc, text)
        assert result.decision == "allow" and result.categories == {}, text


# ---- regression: neighbouring categories ---------------------------------------------------------------------------------
def test_phone_detection_is_unchanged(svc):
    for text in ("call 919876543210", "call 9876543210", "call +91 98765 43210", "call 98765 43210"):
        result = scan(svc, text)
        assert result.categories == {"PHONE_NUMBER": 1} and result.decision == "redact", text
    # Phase 3.11 fix 4: a low-confidence phone match right after "ref no" is no longer flagged (tests/test_privacy_pipeline.py
    # A3d); it is still not a bank account either. Without a reference word, the 5+5 digit phone false positive remains.
    assert scan(svc, f"ref no {ACCOUNT}").categories == {}
    assert scan(svc, "12345 67890").categories == {"PHONE_NUMBER": 1}


@pytest.mark.parametrize("text", [
    "account number 4532015112830366",            # card-checksum-valid 16 digits
    "bank account 4111111111111111",
])
def test_card_like_numbers_after_an_account_label_remain_blocked_and_cards_stay_cards(svc, text):
    result = scan(svc, text)
    assert result.decision == "block" and "CREDIT_CARD" in result.categories


def test_card_numbers_without_an_account_label_are_still_cards_only(svc):
    assert scan(svc, "card 4111 1111 1111 1111").categories == {"CREDIT_CARD": 1}


def test_us_bank_number_still_covers_short_labelled_runs(svc):
    result = scan(svc, "account number 12345678")
    assert result.categories == {"US_BANK_NUMBER": 1} and result.decision == "block"


def test_aadhaar_pan_ifsc_upi_are_unchanged_next_to_the_new_rule(svc):
    text = ("Aadhaar 2345 6789 0123, uid 234567890123, PAN ABCDE1234F, pan is abcde1234f, IFSC ABCD0123456, "
            "upi synthetic.user@okhdfcbank, password is Hunter2xyz")
    categories = scan(svc, text).categories
    for expected in ("IN_AADHAAR", "IN_PAN", "IFSC_CODE", "UPI_ID", "PASSWORD_OR_SECRET"):
        assert expected in categories, categories
    assert "IN_BANK_ACCOUNT" not in categories


# ---- chat: blocking, redaction, provider payload, logs ---------------------------------------------------------------------
@pytest.fixture
def provider():
    return FakeProvider(OK_RESULT)


@pytest.fixture
def client(make_client, provider):
    return make_client(provider)


def chat(client, text, **extra):
    return client.post("/api/chat", json={"messages": [{"role": "user", "content": text}], **extra})


@pytest.mark.parametrize("text, value", [
    (f"a/c no {ACCOUNT}, please remember it", ACCOUNT),
    ("A/C No: 9876543210 is mine", "9876543210"),
    (f"bank account number: {ACCOUNT_LONG}", ACCOUNT_LONG),
])
def test_account_number_never_reaches_the_provider(client, provider, text, value):
    for ack in (False, True):
        r = chat(client, text, privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_blocked"
        assert value not in r.text
    assert provider.calls == 0 and not hasattr(provider, "last_messages")


def test_redaction_leaves_only_the_placeholder_and_the_provider_receives_only_that(client, provider):
    red = client.post("/api/privacy/redact", json={"text": f"Send it to a/c no {ACCOUNT}, IFSC HDFC0001234 please"}).json()
    assert red["redacted_text"] == "Send it to a/c no [IN_BANK_ACCOUNT], IFSC [IFSC_CODE] please", red["redacted_text"]
    assert red["scan"]["decision"] == "allow"
    assert chat(client, red["redacted_text"]).status_code == 200
    payload = "\n".join(m.content for m in provider.last_messages)
    assert "[IN_BANK_ACCOUNT]" in payload and ACCOUNT not in payload and "HDFC0001234" not in payload


def test_card_checksum_lookalike_is_redacted_completely(client):
    red = client.post("/api/privacy/redact", json={"text": f"bank account number: {ACCOUNT_LONG} thanks"}).json()
    assert ACCOUNT_LONG not in red["redacted_text"] and red["scan"]["decision"] == "allow"


def test_account_number_is_not_written_to_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    text = f"a/c no {ACCOUNT} and account number: 987654321098"
    out = chat(client, text).text + client.post("/api/privacy/scan", json={"text": text}).text + caplog.text
    assert ACCOUNT not in out and "987654321098" not in out


# ---- replies: redacted like US_BANK_NUMBER ---------------------------------------------------------------------------------
def test_a_reply_containing_a_labelled_account_number_is_redacted():
    settings = Settings(_env_file=None)
    service = ResponsePrivacyService(settings, shared_detector(settings.privacy_min_score))
    out, summary, failure = service._scan(f"Your account number is {ACCOUNT}, keep it safe.")
    assert failure is None and summary.status == "redacted" and "IN_BANK_ACCOUNT" in summary.categories
    assert ACCOUNT not in out and "[IN_BANK_ACCOUNT]" in out


# ---- documents -------------------------------------------------------------------------------------------------------------
def test_document_with_account_number_stops_for_review_and_only_the_placeholder_is_embedded():
    client, store, embedder, provider = build()
    text = f"Payment note. Please wire the refund to a/c no {ACCOUNT}. Thanks for reading this synthetic note.".encode()
    doc = upload(client, text).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["required_action"] == "redact"
    assert doc["privacy"]["categories"].get("IN_BANK_ACCOUNT") == 1
    assert embedder.calls == []
    refused = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "confirm"}, headers={"X-Document-Scope": SCOPE_A})
    assert refused.status_code == 422 and embedder.calls == []
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "[IN_BANK_ACCOUNT]" in sent and ACCOUNT not in sent
