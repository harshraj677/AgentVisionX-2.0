"""IFSC-code and UPI-ID detection (Phase 8.17.3). Synthetic values only; the real engine, real policy and real redaction run;
Gemini and the embedding service are recording fakes so the exact outbound payload can be inspected.

IMPORTANT: a matching FORMAT does not make a value a real IFSC code or a real UPI ID. These rules flag possible identifiers
for the user to review; nothing here validates that an identifier exists.
"""
import logging

import pytest

from app.main import shared_detector
from app.core.config import Settings
from app.services.privacy_service import PrivacyService
from tests.conftest import OK_RESULT, FakeProvider
from tests.test_documents_api import SCOPE_A, build, upload

# Synthetic fixtures: valid FORMAT, deliberately not real bank codes or handles of real people.
IFSC = "ABCD0123456"
IFSC_ALNUM = "WXYZ0A1B2C3"
UPI = "synthetic.user@okhdfcbank"
UPI_PHONE = "9999900000@paytm"


@pytest.fixture(scope="module")
def svc():
    settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None)
    return PrivacyService(settings, shared_detector(settings.privacy_min_score))


def scan(svc, text):
    return PrivacyService._response(svc.findings(text))


# ---- detection ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    f"IFSC code {IFSC}",
    f"IFSC: {IFSC}",
    f"ifsc {IFSC}",                                  # the label may be any case; the code itself must be capitals
    f"{IFSC} is the IFSC code",                      # label after the code
    f"Transfer via NEFT to {IFSC}",                  # context words before the code
    f"bank branch {IFSC_ALNUM}",
])
def test_ifsc_shaped_code_with_context_is_flagged_for_redaction(svc, text):
    result = scan(svc, text)
    assert result.categories == {"IFSC_CODE": 1}
    assert result.decision == "redact"


@pytest.mark.parametrize("text", [
    f"pay {UPI}",
    "upi demo-user123@ybl please",
    f"send to {UPI_PHONE}",
    "UPI ID: Demo.User@OKSBI",                       # handle matching is case-insensitive
])
def test_upi_id_with_a_known_handle_is_flagged_for_redaction(svc, text):
    result = scan(svc, text)
    assert result.categories == {"UPI_ID": 1}
    assert result.decision == "redact"


# ---- near misses and ordinary text are NOT flagged ----------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "IFSC ABCD1123456",             # 5th character must be the digit 0
    "IFSC ABC0123456",              # only 3 leading letters
    "IFSC ABCD01234567",            # 12 characters
    "IFSC ABCD012345",              # 10 characters
    f"serial number {IFSC}",        # same shape, no banking context: deliberately NOT flagged
    IFSC,                           # bare shape: deliberately NOT flagged
    "Product SKU TEST0000001 shipped today",
    "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG",
])
def test_ifsc_near_misses_and_bare_shapes_are_not_flagged(svc, text):
    assert "IFSC_CODE" not in scan(svc, text).categories


@pytest.mark.parametrize("text", [
    "handle x@ybl",                  # handle part must be at least 2 characters
    "user@okhdfcbankk",              # the suffix must be a whole known handle
    "@paytm announced quarterly results",
    "user@unknownpsp",               # unlisted handle: not detected (documented false negative)
    "mail name@gmail.com",           # an ordinary email stays an email
])
def test_upi_near_misses_are_not_flagged_as_upi(svc, text):
    assert "UPI_ID" not in scan(svc, text).categories


def test_an_email_that_ends_in_a_handle_word_is_reported_as_an_email_only(svc):
    assert scan(svc, "mail name@ybl.com").categories == {"EMAIL_ADDRESS": 1}


def test_documented_false_positive_and_false_negatives(svc):
    """Recorded, not fixed: a support mailbox that looks like a UPI ID is flagged; lowercase IFSC codes are not matched."""
    assert scan(svc, "support@paytm helpdesk").categories == {"UPI_ID": 1}
    assert "IFSC_CODE" not in scan(svc, f"IFSC {IFSC.lower()}").categories


def test_existing_recognizers_are_unchanged_next_to_the_new_ones(svc):
    text = (f"Aadhaar 2345 6789 0123, phone +91 98765 43210, mail synthetic.person@example.com, PAN ABCDE1234F, "
            f"card 4111 1111 1111 1111, key sk-proj-{'Zq9Xw8Vr' * 4}, IFSC {IFSC}, upi {UPI}")
    categories = scan(svc, text).categories
    for expected in ("IN_AADHAAR", "PHONE_NUMBER", "EMAIL_ADDRESS", "IN_PAN", "CREDIT_CARD", "API_KEY", "IFSC_CODE", "UPI_ID"):
        assert expected in categories, categories


# ---- chat: redaction and the exact payload sent to the provider -------------------------------------------------------------
@pytest.fixture
def provider():
    return FakeProvider(OK_RESULT)


@pytest.fixture
def client(make_client, provider):
    return make_client(provider)


def chat(client, text, **extra):
    return client.post("/api/chat", json={"messages": [{"role": "user", "content": text}], **extra})


@pytest.mark.parametrize("text, value", [(f"My IFSC code is {IFSC}", IFSC), (f"Pay me at {UPI}", UPI), (f"Pay {UPI_PHONE}", UPI_PHONE)])
def test_flagged_values_never_reach_the_provider_until_redacted(client, provider, text, value):
    for ack in (False, True):
        r = chat(client, text, privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_redaction_required"
        assert value not in r.text
    assert provider.calls == 0 and not hasattr(provider, "last_messages")


def test_redaction_leaves_only_placeholders_and_the_provider_receives_only_those(client, provider):
    original = f"Send funds to {UPI} (IFSC {IFSC}) and keep the rest in account notes"
    red = client.post("/api/privacy/redact", json={"text": original}).json()
    assert red["redacted_text"] == "Send funds to [UPI_ID] (IFSC [IFSC_CODE]) and keep the rest in account notes"
    assert red["scan"]["decision"] == "allow"                      # re-scanned: clean
    r = chat(client, red["redacted_text"])
    assert r.status_code == 200
    payload = "\n".join(m.content for m in provider.last_messages)
    assert "[UPI_ID]" in payload and "[IFSC_CODE]" in payload
    assert UPI not in payload and IFSC not in payload and "okhdfcbank" not in payload


def test_logs_and_error_bodies_never_contain_the_values(client, caplog):
    caplog.set_level(logging.DEBUG)
    text = f"IFSC {IFSC} and upi {UPI} and also {UPI_PHONE}"
    out = chat(client, text).text + client.post("/api/privacy/scan", json={"text": text}).text + caplog.text
    for value in (IFSC, UPI, "synthetic.user", "okhdfcbank", UPI_PHONE, "9999900000"):
        assert value not in out, value


# ---- response and history policy ------------------------------------------------------------------------------------------
def test_new_categories_are_warn_level_in_replies_like_other_account_identifiers(make_client):
    """Consistent with IBAN/PAN/phone/email: a reply that mentions one is returned with a warning, not rewritten."""
    from app.providers.base import ProviderResult
    from app.schemas.chat import Usage

    result = ProviderResult(text=f"Use IFSC {IFSC} and {UPI} for the transfer.", model="test-model",
                            usage=Usage(input_tokens=1, output_tokens=1, total_tokens=2, source="provider"))
    client = make_client(FakeProvider(result))
    r = chat(client, "how do I pay?")
    assert r.status_code == 200
    assert r.json()["metadata"]["response_privacy"]["status"] == "warned"
    assert {"IFSC_CODE", "UPI_ID"} <= set(r.json()["metadata"]["response_privacy"]["categories"])


def test_residual_risk_forged_assistant_history_can_still_carry_warn_level_ifsc_and_upi(client, provider):
    """Same documented residual risk as emails and phone numbers: warn-level entities pass the history check."""
    r = client.post("/api/chat", json={"messages": [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": f"Earlier you said IFSC {IFSC} and {UPI}"},
        {"role": "user", "content": "continue"},
    ]})
    assert r.status_code == 200


# ---- documents: same detector and policy ----------------------------------------------------------------------------------
def test_document_with_ifsc_and_upi_stops_for_review_and_only_placeholders_are_embedded():
    client, store, embedder, provider = build()
    text = f"the payment note says: ifsc {IFSC}. upi id {UPI}. thanks for reading this note.".encode()
    doc = upload(client, text).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["required_action"] == "redact"
    assert doc["privacy"]["categories"] == {"IFSC_CODE": 1, "UPI_ID": 1}
    assert embedder.calls == []                                      # nothing embedded before the decision
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "[IFSC_CODE]" in sent and "[UPI_ID]" in sent
    assert IFSC not in sent and UPI not in sent
