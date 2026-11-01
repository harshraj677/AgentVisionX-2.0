"""Phase 8.x privacy verification: what the scanner REALLY detects, and what a provider/embedder would ACTUALLY receive.

Everything here is synthetic (no real Aadhaar/phone/bank/card/key values) and offline: the real Presidio engine and the real
default policy run; Gemini and the embedding service are recording fakes, so the exact outbound payload can be inspected.

Two kinds of tests:
  * behaviour that must hold today (detection, gating, redaction, payload contents, fail-closed, log hygiene);
  * KNOWN GAPS, written as xfail(strict=True): the desired behaviour is asserted, it currently fails, and the day someone
    closes the gap the strict xfail turns into a failure that forces this file (and the README limitations) to be updated.
"""
import logging

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.services.privacy_service import PrivacyService
from tests.conftest import OK_RESULT, FakeProvider
from tests.test_documents_api import SCOPE_A, build, upload

# ---- synthetic fixtures ----------------------------------------------------------------------------------------------
AADHAAR_VALID_START = "2345 6789 0123"       # grouped 4-4-4, first digit 2-9 (the only shape the rule accepts)
AADHAAR_LEADING_ONE = "1234 5678 9012"       # the identifier from the manual chat test: first digit 1
PHONE_IN = "+91 98765 43210"
EMAIL = "synthetic.person@example.com"
PAN = "ABCDE1234F"
CARD = "4111 1111 1111 1111"                 # well-known Visa test number
API_KEY = "sk-proj-" + "Zq9Xw8Vr" * 4
PASSWORD_LINE = "password = Hunter2xyz"
PRIVATE_KEY = "-----BEGIN RSA PRIVATE KEY-----\nMIIBsynthetic\n-----END RSA PRIVATE KEY-----"
BANK_ACCOUNT = "account number 123456789012345"


@pytest.fixture(scope="module")
def svc():
    from app.main import shared_detector

    settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None)
    return PrivacyService(settings, shared_detector(settings.privacy_min_score))


def scan(svc, text):
    findings = svc.findings(text)
    return PrivacyService._response(findings)


# ---- A. detection: what is implemented -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, category, decision",
    [
        (f"My Aadhaar number is {AADHAAR_VALID_START}", "IN_AADHAAR", "block"),
        (f"Aadhaar {AADHAAR_VALID_START.replace(' ', '-')}", "IN_AADHAAR", "block"),
        (f"call {PHONE_IN}", "PHONE_NUMBER", "redact"),
        ("call 98765 43210", "PHONE_NUMBER", "redact"),
        ("call 9876543210", "PHONE_NUMBER", "redact"),
        (f"mail {EMAIL} now", "EMAIL_ADDRESS", "redact"),
        (f"PAN is {PAN}", "IN_PAN", "redact"),
        (f"card {CARD}", "CREDIT_CARD", "block"),
        (f"card {CARD.replace(' ', '-')}", "CREDIT_CARD", "block"),
        ("card 4111111111111111", "CREDIT_CARD", "block"),
        (f"key {API_KEY}", "API_KEY", "block"),
        ("aws AKIA" + "ABCDEFGHIJKLMNOP", "API_KEY", "block"),
        (PASSWORD_LINE, "PASSWORD_OR_SECRET", "block"),
        (PRIVATE_KEY, "PRIVATE_KEY", "block"),
        ("-----BEGIN PRIVATE KEY-----\nabc", "PRIVATE_KEY", "block"),
        # Phase 3.5B: a labelled 9-18 digit run is now named by the more specific IN_BANK_ACCOUNT rule (higher score wins the
        # merge). Same decision (block) as before; labelled 8-digit runs are still named US_BANK_NUMBER (tests/test_bank_account.py).
        (BANK_ACCOUNT, "IN_BANK_ACCOUNT", "block"),
        ("Ravi Kumar from Pune", "PERSON", "warn"),  # NER: heuristic, can miss or mislabel
    ],
)
def test_detected_categories_and_policy_decisions(svc, text, category, decision):
    result = scan(svc, text)
    assert category in result.categories, result.categories
    assert result.decision == decision


def test_benign_text_is_allowed(svc):
    assert scan(svc, "Explain how HTTP caching works in two sentences.").decision == "allow"


# ---- A2. grouped 12-digit identifiers: any first digit (Phase 8.17.2 fix) ---------------------------------------------
# The rule flags a POSSIBLE sensitive identifier. It does not claim the number is a valid Aadhaar.
@pytest.mark.parametrize("first", ["0", "1", "2", "9"])
@pytest.mark.parametrize("sep", [" ", "-"])
def test_grouped_12_digit_identifier_is_flagged_for_any_first_digit(svc, first, sep):
    number = sep.join([f"{first}234", "5678", "9012"])
    result = scan(svc, f"my number is {number}")
    assert "IN_AADHAAR" in result.categories
    assert result.decision == "block"  # unchanged policy for IN_AADHAAR


@pytest.mark.parametrize("text", [
    "The original test number is 1234 5678 9012",
    "1234 5678 9012",
    "Aadhaar: 0123 4567 8901.",
    "ids 1234 5678 9012 and 9876 5432 1098",
])
def test_the_manual_test_identifier_is_now_found_in_realistic_sentences(svc, text):
    assert scan(svc, text).decision == "block"


@pytest.mark.parametrize("text", [
    "Upgrade to version 1.2.3 before 2026-10-18 and review 1,234,567 rupees of costs.",
    "The pin code is 411001 and the meeting is at 10:30 to 11:45 in room 4.",
    "Only two groups here: 1234 5678 and nothing more.",
    "Explain how HTTP caching works in two sentences.",
])
def test_benign_numeric_text_is_still_allowed(svc, text):
    result = scan(svc, text)
    assert result.decision == "allow" and result.categories == {}


# Phase 3.11 fix 2: three groups that are ALL years 1900-2099 are not treated as a grouped Aadhaar-like number.
@pytest.mark.parametrize("text", [
    "FY 2021-2022-2023",
    "2019 2020 2021",
    "1999 2000 2001",
    "Aadhaar 2023 2024 2025",            # accepted: even with a label, three years are not flagged (a random number is ~never all years)
    "years 2021 2022 2023",
    "reporting periods 1900 1950 2099",
])
def test_three_year_groups_are_not_flagged_as_aadhaar(svc, text):
    assert "IN_AADHAAR" not in scan(svc, text).categories, text


@pytest.mark.parametrize("text", [
    "1234 5678 9012",
    "2345 6789 0123",
    "0123 4567 8901",
    "9876 5432 1098",
    "2021 5678 9012",                    # one year-like group is not enough
    "2021 2022 9012",                    # two are not enough either
    "1899 2000 2001",                    # 1899 is outside 1900-2099
    "2021 2022 2100",                    # 2100 is outside 1900-2099
    "2021-2022 2023 5678",               # the last three groups are not all years
])
def test_non_year_grouped_numbers_are_still_blocked(svc, text):
    result = scan(svc, text)
    assert "IN_AADHAAR" in result.categories and result.decision == "block", (text, result.categories)


def test_a_mistyped_card_number_that_fails_luhn_is_still_blocked_by_the_grouped_rule(svc):
    """Trade-off kept on purpose: the card recognizer needs a valid Luhn checksum, so a mistyped 16-digit card number is not a
    CREDIT_CARD. The grouped 4-4-4 rule still blocks its first 12 digits. The final group (here 1112) is outside that span and
    stays in redacted text: a partial safeguard, not a card detector."""
    result = scan(svc, "card 4111 1111 1111 1112")
    assert result.categories == {"IN_AADHAAR": 1} and result.decision == "block"


def test_other_detectors_flag_some_harmless_numbers_documented_false_positives(svc):
    """Not caused by the Aadhaar rule (these fire from Presidio's phone and name recognizers). Recorded so the risk is visible."""
    assert scan(svc, "12345 67890").categories == {"PHONE_NUMBER": 1}          # any 5+5 digit pair looks like a phone number
    assert "IN_AADHAAR" not in scan(svc, "ratio 1234:5678:9012").categories   # colons are not Aadhaar grouping


def test_false_positive_risk_a_16_digit_grouped_non_card_number_is_also_flagged(svc):
    """Accepted trade-off of the broader rule (an overlapping span is merged and the strictest action wins). A 4-4-4-4
    number that is not a valid card is flagged because its last three groups look like a 12-digit identifier."""
    result = scan(svc, "serial 1234 5678 9012 3456")
    assert result.decision == "block" and "IN_AADHAAR" in result.categories


def test_redaction_of_multiple_identifiers_leaves_only_the_placeholder(client):
    out = client.post("/api/privacy/redact", json={"text": "ids 0123 4567 8901 and 1234 5678 9012 end"}).json()
    assert out["redacted_text"] == "ids [IN_AADHAAR] and [IN_AADHAAR] end"
    assert out["scan"]["decision"] == "allow"  # the redacted text was re-scanned and is clean


# ---- A3. passwords in prose (Phase 3.2) --------------------------------------------------------------------------------
# keyword (password/passwd/pwd/passcode/passphrase) + is/was/=/: + a value of 6+ characters that has a digit or a symbol.
PROSE_PASSWORDS = [
    ("my password is Hunter2xyz", "Hunter2xyz"),
    ("my password is Hunter2xyz ok", "Hunter2xyz"),
    ("the passcode was Blue7Tiger!", "Blue7Tiger!"),
    ("Password: is Zx9#kLm2", "Zx9#kLm2"),
    ("passwd is Qw3rty99", "Qw3rty99"),
    ("pwd was Ab1cdefg", "Ab1cdefg"),
    ("The passphrase is 'Tr0ub4dor' for now", "Tr0ub4dor"),
    ("PASSWORD IS Hunter2xyz", "Hunter2xyz"),
    ("password = Hunter2xyz", "Hunter2xyz"),
]


@pytest.mark.parametrize("text, secret", PROSE_PASSWORDS)
def test_password_in_prose_is_blocked_and_redacted(svc, client, text, secret):
    result = scan(svc, text)
    assert result.decision == "block" and "PASSWORD_OR_SECRET" in result.categories
    out = client.post("/api/privacy/redact", json={"text": text}).json()
    assert secret not in out["redacted_text"] and "[PASSWORD_OR_SECRET]" in out["redacted_text"]
    assert out["scan"]["decision"] == "allow"  # the redacted text was re-scanned and is clean


@pytest.mark.parametrize("text", [
    "password is required",
    "the password is incorrect",
    "password is case-sensitive",
    "password is 8 characters minimum",
    "Your password is too short, please choose another",
    "the password was reset yesterday",
    "a strong password is a long phrase",
    "the password policy is described in section 4",
])
def test_ordinary_sentences_about_passwords_stay_allowed(svc, text):
    result = scan(svc, text)
    assert "PASSWORD_OR_SECRET" not in result.categories


def test_password_in_prose_never_reaches_the_provider_and_the_error_has_no_value(client, provider):
    for ack in (False, True):
        r = chat(client, "my password is Hunter2xyz, please remember it", privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_blocked"
        assert "Hunter2xyz" not in r.text
    assert provider.calls == 0 and not hasattr(provider, "last_messages")


def test_redacted_password_in_prose_reaches_the_provider_only_as_a_placeholder(client, provider):
    red = client.post("/api/privacy/redact", json={"text": "my password is Hunter2xyz, please remember it"}).json()
    r = chat(client, red["redacted_text"])
    assert r.status_code == 200
    payload = sent_text(provider)
    assert "[PASSWORD_OR_SECRET]" in payload and "Hunter2xyz" not in payload


def test_password_in_prose_is_not_written_to_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    text = "my password is Hunter2xyz and the passcode was Blue7Tiger!"
    out = chat(client, text).text + client.post("/api/privacy/scan", json={"text": text}).text + caplog.text
    assert "Hunter2xyz" not in out and "Blue7Tiger" not in out


def test_document_with_password_in_prose_stops_for_review_and_is_redacted_before_embedding():
    client, store, embedder, provider = build()
    doc = upload(client, doc_text("my password is Hunter2xyz")).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["categories"].get("PASSWORD_OR_SECRET") == 1
    assert embedder.calls == []  # nothing embedded before the decision
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "[PASSWORD_OR_SECRET]" in sent and "Hunter2xyz" not in sent


# ---- A3b. password false positives (Phase 3.11, fix 1) -------------------------------------------------------------------
# A value that is exactly a stop-word (after stripping <> and trailing . , ; : ! ?) or only masking characters is not a secret.
@pytest.mark.parametrize("text", [
    "password: required",
    "forgot password: click the link",
    "password: ********",
    "password is mandatory!",
    "password: unknown",
    "password: <hidden>",
    "set password: xxxxxxxx",
    "Password: Required.",
    "password: optional",
    "password: invalid",
    "password: expired",
    "password: missing",
    "password: empty",
    "api key: required",
    "secret: hidden",
    "password is ******",
    "password: ••••••••",
    "password = '********'",
    "password: ----",
    "password: ####",
    "the passcode was expired!",
])
def test_stop_word_or_masked_password_values_are_not_flagged(svc, text):
    assert "PASSWORD_OR_SECRET" not in scan(svc, text).categories, text


@pytest.mark.parametrize("text, secret", [
    ("password: letmein", "letmein"),
    ("password=changeme", "changeme"),
    ("password = hunter", "hunter"),
    ("password is Sunshine!", "Sunshine!"),
    ("password: Hunter2xyz", "Hunter2xyz"),
    ("password: required123", "required123"),     # a stop-word prefix is not the stop-word
    ("password: clicker99", "clicker99"),
    ("password: ****abc1", "****abc1"),            # partly masked is still a value
    ("password: x9x9x9", "x9x9x9"),
    ("password is Mandatory1!", "Mandatory1!"),
    ("password: requiredd", "requiredd"),
    ("my password is Hunter2xyz", "Hunter2xyz"),
])
def test_genuine_password_values_next_to_the_stop_word_rule_are_still_blocked(svc, client, text, secret):
    result = scan(svc, text)
    assert "PASSWORD_OR_SECRET" in result.categories and result.decision == "block", (text, result.categories)
    out = client.post("/api/privacy/redact", json={"text": text}).json()
    assert secret not in out["redacted_text"] and out["scan"]["decision"] == "allow"


# ---- A3c. IBAN containment (Phase 3.11, fix 3) --------------------------------------------------------------------------
# A spaced IBAN contains three 4-digit groups that the grouped Aadhaar rule also matches. When that Aadhaar-like span lies
# entirely inside a (checksum-validated) IBAN_CODE finding, it is dropped, so the IBAN keeps its own category and policy (redact).
SPACED_IBAN = "GB82 WEST 1234 5698 7654 32"      # the well-known documentation example; valid mod-97 checksum


@pytest.mark.parametrize("text", [
    f"IBAN: {SPACED_IBAN}",
    SPACED_IBAN,
    f"pay to {SPACED_IBAN} today",
    "DE89 3704 0044 0532 0130 00",
    "FR14 2004 1010 0505 0001 3M02 606",
])
def test_spaced_iban_is_classified_as_iban_and_redacted_not_blocked_as_aadhaar(svc, text):
    result = scan(svc, text)
    assert result.categories == {"IBAN_CODE": 1} and result.decision == "redact", result.categories


def test_unspaced_iban_is_unchanged(svc):
    result = scan(svc, "iban GB82WEST12345698765432")
    assert "IBAN_CODE" in result.categories and "IN_AADHAAR" not in result.categories and result.decision == "redact"


def test_aadhaar_like_number_outside_the_iban_is_still_blocked(svc):
    result = scan(svc, f"IBAN {SPACED_IBAN} and Aadhaar 2345 6789 0123")
    assert result.categories == {"IBAN_CODE": 1, "IN_AADHAAR": 1} and result.decision == "block"


def test_containment_needs_a_validated_iban(svc):
    """GB00... fails the IBAN checksum, so there is no IBAN_CODE finding and the grouped digits are still blocked."""
    result = scan(svc, "GB00 WEST 1234 5698 7654 32")
    assert "IBAN_CODE" not in result.categories and result.categories.get("IN_AADHAAR") == 1 and result.decision == "block"


def test_spaced_iban_redaction_uses_the_iban_placeholder_and_rescans_clean(client):
    out = client.post("/api/privacy/redact", json={"text": f"IBAN: {SPACED_IBAN} thanks"}).json()
    assert out["redacted_text"] == "IBAN: [IBAN_CODE] thanks" and out["scan"]["decision"] == "allow"


def test_spaced_iban_in_chat_requires_redaction_and_never_reaches_the_provider(client, provider):
    for ack in (False, True):
        r = chat(client, f"my IBAN is {SPACED_IBAN}", privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_redaction_required"
        assert "5698" not in r.text and "WEST" not in r.text
    assert provider.calls == 0


def test_response_privacy_is_not_changed_by_the_input_side_iban_containment():
    """Deliberately NOT applied to replies: there IBAN is 'warn' and IN_AADHAAR 'redact', so applying containment would let a
    spaced IBAN come back unredacted. Replies keep the earlier (stricter) behaviour."""
    from app.services.response_privacy_service import ResponsePrivacyService

    settings = Settings(_env_file=None)
    from app.main import shared_detector

    service = ResponsePrivacyService(settings, shared_detector(settings.privacy_min_score))
    out, summary, failure = service._scan(f"Transfer to {SPACED_IBAN} please.")
    assert failure is None and summary.status == "redacted" and "5698" not in out


# ---- A3d. reference-context phone false positives (Phase 3.11, fix 4) --------------------------------------------------
# Only LOW-confidence (0.4, the minimum) phone findings, only directly after ref/reference/invoice/order/tracking/txn/transaction/
# ticket/case/isbn (+ optional no/number/num/id/#), and never a value shaped like an Indian mobile ((+)91 + 6-9 + 9 digits).
@pytest.mark.parametrize("text", [
    "ref no 12345678901",
    "invoice 12345678901",
    "order 1234567890",
    "case #12345678901",
    "tracking id 12345678901",
    "isbn 12345678901",
    "reference no. 2345678901",
    "ticket: 12345678901",
    "order id: 12345678901",
    "Transaction 12345678901",
    "TXN NUM 12345678901",
])
def test_low_confidence_phone_match_after_a_reference_word_is_not_flagged(svc, text):
    assert "PHONE_NUMBER" not in scan(svc, text).categories, text


@pytest.mark.parametrize("text", [
    "call 919876543210",                 # 0.4, phone context
    "call 9876543210",                   # 0.6 (Indian-mobile rule)
    "call +91 98765 43210",              # 0.7
    "+91-98765-43210",
    "reference 415-555-2671",            # 0.65, higher than the filter's score
    "txn id 9876543210",                 # 0.6 after a reference word: kept
    "invoice 9876543210",                # 0.6 after a reference word: kept
    "order number 98765 43210",          # 0.75 after a reference word: kept
    "ref no 919876543210",               # 0.4, but shaped like an Indian mobile: kept
    "invoice +919876543210",
    "12345 67890",                       # 0.4 without a reference word: kept (documented false positive)
    "preference 12345678901",            # 'ref' inside another word is not the context
    "refund 12345678901",
    "ref no is below. Call 12345678901",  # the reference word is not directly before the number
])
def test_other_phone_matches_are_unchanged(svc, text):
    result = scan(svc, text)
    assert "PHONE_NUMBER" in result.categories and result.decision == "redact", (text, result.categories)


# ---- A4. ungrouped 12-digit identifiers: only with an identity label right before the number (Phase 3.3) -------------
# No checksum (Verhoeff) is checked: the label is the only evidence, so any 12 digits after it are flagged.
UNGROUPED = "234567890123"


@pytest.mark.parametrize("text", [
    "Aadhaar 234567890123",
    "uid: 234567890123",
    "aadhar no 234567890123",
    "AADHAAR 234567890123",
    "UID: 234567890123",
    "Aadhar No. 234567890123",
    "aadhaar   234567890123",
    "Aadhaar:234567890123",
    "Aadhaar : 234567890123",
    "aadhaar number is 234567890123",
    "my Aadhaar card number: 234567890123.",
    "UIDAI id 234567890123",
    "Aadhaar #234567890123",
    "Aadhaar 123456789012",           # any first digit, same as the grouped rule: it flags a possible identifier
    "Aadhaar 919876543210",          # looks like 91 + mobile, but the label says Aadhaar
])
def test_labelled_ungrouped_12_digit_identifier_is_blocked(svc, text):
    result = scan(svc, text)
    assert "IN_AADHAAR" in result.categories and result.decision == "block", result.categories


@pytest.mark.parametrize("text", [
    "order number 234567890123",
    "timestamp 1700000000123",
    "tracking number 234567890123",
    "invoice 234567890123",
    "reference 234567890123",
    "234567890123",
    "Aadhaar 23456789012",            # 11 digits
    "Aadhaar 2345678901234",          # 13 digits
    "uid 1700000000123",              # 13-digit timestamp even with a label
    "Aadhaar linked mobile 919876543210",   # label too far from the number
    "order uid-less 234567890123",
    "Aadhaar is a 12 digit number issued by UIDAI",
    "the uid of the process was 1000",
])
def test_unlabelled_or_wrong_length_digit_runs_are_not_classified_as_aadhaar(svc, text):
    assert "IN_AADHAAR" not in scan(svc, text).categories


@pytest.mark.parametrize("text", ["order number 234567890123", "timestamp 1700000000123", "tracking number 234567890123"])
def test_unrelated_digit_runs_without_identity_context_stay_allowed(svc, text):
    result = scan(svc, text)
    assert result.decision == "allow" and result.categories == {}


def test_phone_detection_for_91_prefixed_numbers_is_unchanged(svc):
    result = scan(svc, "call 919876543210")
    assert result.categories == {"PHONE_NUMBER": 1} and result.decision == "redact"
    assert scan(svc, "call 9876543210").categories == {"PHONE_NUMBER": 1}
    assert scan(svc, f"call {PHONE_IN}").categories == {"PHONE_NUMBER": 1}


def test_labelled_ungrouped_identifier_is_blocked_and_never_reaches_the_provider(client, provider):
    for ack in (False, True):
        r = chat(client, f"Aadhaar {UNGROUPED}, please keep it", privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_blocked"
        assert r.json()["error"]["details"]["categories"] == {"IN_AADHAAR": 1}
        assert UNGROUPED not in r.text and "2345" not in r.text
    assert provider.calls == 0 and not hasattr(provider, "last_messages")


def test_redacted_labelled_ungrouped_identifier_reaches_the_provider_only_as_a_placeholder(client, provider):
    red = client.post("/api/privacy/redact", json={"text": f"uid: {UNGROUPED} is mine"}).json()
    assert red["redacted_text"] == "[IN_AADHAAR] is mine" and red["scan"]["decision"] == "allow"
    assert chat(client, red["redacted_text"]).status_code == 200
    payload = sent_text(provider)
    assert "[IN_AADHAAR]" in payload and UNGROUPED not in payload and "2345" not in payload


def test_labelled_ungrouped_identifier_is_not_written_to_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    text = f"Aadhaar {UNGROUPED}"
    out = chat(client, text).text + client.post("/api/privacy/scan", json={"text": text}).text + caplog.text
    assert UNGROUPED not in out and "2345678" not in out


def test_document_with_labelled_ungrouped_identifier_stops_for_review_and_is_redacted_before_embedding():
    client, store, embedder, provider = build()
    doc = upload(client, doc_text(f"Aadhaar {UNGROUPED}")).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["categories"].get("IN_AADHAAR") == 1
    assert embedder.calls == []
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "[IN_AADHAAR]" in sent and UNGROUPED not in sent and "2345678" not in sent


# ---- A5. lowercase / mixed-case PAN: only directly after a PAN label (Phase 3.4) ---------------------------------------
# Uppercase PANs are still found by shape alone. Lowercase and mixed case need "PAN" / "permanent account number" right before.
@pytest.mark.parametrize("text", [
    "PAN is abcde1234f",
    "pan is abcde1234f",
    "permanent account number: abcde1234f",
    "Permanent Account Number - AbCdE1234f",
    "PAN: ABCDE1234F",                       # uppercase equivalent
    "PAN is AbCdE1234f",                     # mixed case
    "pan abcde1234f",
    "pan:abcde1234f",
    "PAN   :   abcde1234f",
    "Pan No. abcde1234f",
    "my pan card number is abcde1234f.",
    "permanent account no abcde1234f",
    "PAN #abcde1234f",
    "pan=abcde1234f",
])
def test_pan_with_context_is_detected_in_any_case(svc, text):
    result = scan(svc, text)
    assert "IN_PAN" in result.categories and result.decision == "redact", result.categories


def test_repeated_pan_occurrences_are_all_detected(svc):
    result = scan(svc, "PAN abcde1234f and again pan: fghij5678k, also ABCDE1234F")
    assert result.categories["IN_PAN"] == 3 and result.decision == "redact"


@pytest.mark.parametrize("text", [
    "sku abcde1234f",
    "order id abcde1234f",
    "inventory code abcde1234f",
    "abcde1234f",
    "the part number is abcde1234f",
    "company abcde1234f",
    "span abcde1234f",                       # "pan" inside another word
    "pancake abcde1234f",
    "pan-fried abcde1234f",
    "pan abcde12345",                        # wrong shape: last character is a digit
    "pan abcde1234",                         # 9 characters
    "pan abcde1234fg",                       # 11 characters
    "pan abcd1234ef",                        # letters/digits in the wrong places
    "The pan was on the stove; code abcde1234f",   # label too far from the value
    "pan\nabcde1234f",                       # label and value on different lines
])
def test_lowercase_codes_without_a_pan_label_are_not_classified_as_pan(svc, text):
    assert "IN_PAN" not in scan(svc, text).categories


def test_uppercase_pan_behaviour_is_unchanged(svc):
    assert scan(svc, "sku ABCDE1234F").categories.get("IN_PAN") == 1   # shape alone, as before
    assert scan(svc, "PAN is ABCDE1234F").decision == "redact"


def test_pan_redaction_removes_the_value_in_every_case(client):
    out = client.post("/api/privacy/redact", json={"text": "pan is abcde1234f and Permanent Account Number: FGHIJ5678K ok"}).json()
    assert out["redacted_text"] == "pan is [IN_PAN] and Permanent Account Number: [IN_PAN] ok", out["redacted_text"]
    assert out["scan"]["decision"] == "allow"


def test_lowercase_pan_never_reaches_the_provider_until_redacted(client, provider):
    for ack in (False, True):
        r = chat(client, "my pan is abcde1234f, remember it", privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_redaction_required"
        assert "abcde1234f" not in r.text.lower()
    assert provider.calls == 0 and not hasattr(provider, "last_messages")
    red = client.post("/api/privacy/redact", json={"text": "my pan is abcde1234f, remember it"}).json()
    assert chat(client, red["redacted_text"]).status_code == 200
    payload = sent_text(provider)
    assert "[IN_PAN]" in payload and "abcde1234f" not in payload.lower()


def test_lowercase_pan_is_not_written_to_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    text = "pan is abcde1234f"
    out = chat(client, text).text + client.post("/api/privacy/scan", json={"text": text}).text + caplog.text
    assert "abcde1234f" not in out.lower()


def test_document_with_lowercase_pan_stops_for_review_and_is_redacted_before_embedding():
    client, store, embedder, provider = build()
    doc = upload(client, doc_text("pan is abcde1234f")).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["categories"].get("IN_PAN") == 1
    assert embedder.calls == []
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "[IN_PAN]" in sent and "abcde1234f" not in sent.lower()


# ---- B. KNOWN GAPS (desired behaviour, currently NOT met) ------------------------------------------------------------
GAP = "known gap: not detected today; see README 'Known limitations' (privacy engine)"


# ---- C. exact outbound payload (chat) ---------------------------------------------------------------------------------
@pytest.fixture
def provider():
    return FakeProvider(OK_RESULT)


@pytest.fixture
def client(make_client, provider):
    return make_client(provider)


def sent_text(provider) -> str:
    return "\n".join(m.content for m in provider.last_messages)


def chat(client, *msgs, **extra):
    roles = ["user", "assistant"]
    return client.post("/api/chat", json={"messages": [{"role": roles[i % 2], "content": c} for i, c in enumerate(msgs)], **extra})


@pytest.mark.parametrize("text, original", [
    (f"My Aadhaar number is {AADHAAR_VALID_START}", AADHAAR_VALID_START),
    (f"card {CARD}", CARD),
    (f"use {API_KEY}", API_KEY),
    (PASSWORD_LINE, "Hunter2xyz"),
    (PRIVATE_KEY, "MIIBsynthetic"),
])
def test_block_level_values_never_reach_the_provider(client, provider, text, original):
    for ack in (False, True):
        r = chat(client, text, privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_blocked"
        assert original not in r.text and original.replace(" ", "") not in r.text  # the error never echoes the value
    assert provider.calls == 0


@pytest.mark.parametrize("text, original", [(f"mail {EMAIL}", EMAIL), (f"call {PHONE_IN}", PHONE_IN), (f"PAN is {PAN}", PAN)])
def test_redact_level_values_never_reach_the_provider_until_redacted(client, provider, text, original):
    for ack in (False, True):
        r = chat(client, text, privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_redaction_required"
        assert original not in r.text
    assert provider.calls == 0


def test_redacted_text_is_what_the_provider_receives_and_originals_are_absent(client, provider):
    original = f"Aadhaar {AADHAAR_VALID_START}, mail {EMAIL}, phone {PHONE_IN}, key {API_KEY}"
    red = client.post("/api/privacy/redact", json={"text": original}).json()
    assert red["scan"]["decision"] == "allow"  # re-scanned: clean
    r = chat(client, red["redacted_text"])
    assert r.status_code == 200
    payload = sent_text(provider)
    for value in (AADHAAR_VALID_START, EMAIL, PHONE_IN, API_KEY, "98765 43210"):
        assert value not in payload
    for placeholder in ("[IN_AADHAAR]", "[EMAIL_ADDRESS]", "[PHONE_NUMBER]", "[API_KEY]"):
        assert placeholder in payload


def test_warn_level_text_is_sent_unmodified_after_the_user_confirms(client, provider):
    """Documented behaviour, not a bug: 'warn' means the USER decides. After confirmation the original text is sent."""
    r = chat(client, "My name is John Smith, help me write a cover letter", privacy_ack=True)
    assert r.status_code == 200 and "John Smith" in sent_text(provider)


def test_leading_one_number_is_blocked_and_never_reaches_the_provider(client, provider):
    """The identifier from the manual chat test. Before the Phase 8.17.2 fix it was allowed and sent verbatim."""
    for ack in (False, True):
        r = chat(client, f"My Aadhaar number is {AADHAAR_LEADING_ONE}", privacy_ack=ack)
        assert r.status_code == 403 and r.json()["error"]["code"] == "privacy_blocked"
        assert r.json()["error"]["details"]["categories"] == {"IN_AADHAAR": 1}
        assert "1234" not in r.text and "9012" not in r.text  # the error carries offsets and categories, never the value
    assert provider.calls == 0 and not hasattr(provider, "last_messages")  # nothing was handed to the provider at all


def test_redacted_leading_one_number_reaches_the_provider_only_as_a_placeholder(client, provider):
    red = client.post("/api/privacy/redact", json={"text": f"My Aadhaar number is {AADHAAR_LEADING_ONE}, please mask it"}).json()
    assert red["redacted_text"] == "My Aadhaar number is [IN_AADHAAR], please mask it"
    r = chat(client, red["redacted_text"])
    assert r.status_code == 200
    payload = sent_text(provider)
    assert "[IN_AADHAAR]" in payload and "1234" not in payload and "5678" not in payload and "9012" not in payload


def test_scanner_failure_fails_closed_for_chat(client, provider, monkeypatch):
    monkeypatch.setattr(client.app.state.privacy.detector, "detect", lambda text: (_ for _ in ()).throw(RuntimeError("boom")))
    r = chat(client, "a perfectly ordinary question")
    assert r.status_code == 503 and r.json()["error"]["code"] == "privacy_engine_unavailable"
    assert provider.calls == 0


LEAK_TEXT = f"Aadhaar {AADHAAR_VALID_START} also {AADHAAR_LEADING_ONE} phone {PHONE_IN} mail {EMAIL} pan {PAN} card {CARD} {PASSWORD_LINE}"
# Full synthetic values plus fragments that keep a separator (space) or letters. Bare 4-digit pieces such as "2345" or "4111" are
# NOT used: every request writes a random 12-hex-character request ID into the logs and error bodies, and such an ID can contain
# "2345" or "4111" by chance (a false failure seen once in a full run; reproduced below).
LEAK_MARKERS = (
    AADHAAR_VALID_START, "2345 6789", "6789 0123", AADHAAR_LEADING_ONE, "1234 5678", "5678 9012",
    PHONE_IN, "98765 43210", EMAIL, "synthetic.person", PAN, CARD, "4111 1111", "Hunter2xyz",
)


def leaked(out: str) -> list[str]:
    return [m for m in LEAK_MARKERS if m in out]


def leak_output(client, caplog) -> str:
    caplog.set_level(logging.DEBUG)
    bodies = [chat(client, LEAK_TEXT).text, client.post("/api/privacy/scan", json={"text": LEAK_TEXT}).text]
    return caplog.text + "".join(bodies)


def test_logs_and_errors_never_contain_the_original_values(client, caplog):
    out = leak_output(client, caplog)
    assert not leaked(out), leaked(out)


def test_a_request_id_that_contains_short_digit_runs_is_not_a_false_leak(client, caplog, monkeypatch):
    """Regression for the intermittent failure: force a request ID made of '2345' and '4111' (valid hex). The old check, which
    looked for the bare substrings, fails on it although nothing leaked; the current markers do not."""
    import types
    import uuid

    import app.main as main

    forced = uuid.UUID("23454111" + "0" * 24)          # hex[:12] == "234541110000"
    monkeypatch.setattr(main, "uuid", types.SimpleNamespace(uuid4=lambda: forced))
    out = leak_output(client, caplog)
    assert "234541110000" in out                                        # the forced ID really is in the logs / error body
    assert [v for v in ("2345", "4111") if v in out] == ["2345", "4111"]  # the old bare-substring check would have failed
    assert not leaked(out)                                              # the current check does not


def test_the_leak_check_still_catches_a_real_leak():
    assert leaked(f"request_id=234541110000 text={AADHAAR_VALID_START}") == [AADHAAR_VALID_START, "2345 6789", "6789 0123"]
    assert "Hunter2xyz" in leaked("password = Hunter2xyz")
    assert CARD in leaked(f"card {CARD}") and EMAIL in leaked(f"mail {EMAIL}")
    assert leaked("request_id=234541110000 status=blocked categories={'IN_AADHAAR': 1}") == []


# ---- D. documents: same detector and policy, applied per page ----------------------------------------------------------
def doc_text(secret: str) -> bytes:
    return (f"Employee onboarding note. Equipment is provided by the IT department. Reference value: {secret}. "
            "Remote work requires manager approval and a signed agreement.").encode()


def test_document_with_block_level_value_stops_for_review_and_nothing_is_embedded():
    client, store, embedder, provider = build()
    doc = upload(client, doc_text(f"Aadhaar {AADHAAR_VALID_START}")).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["required_action"] == "redact"
    assert doc["privacy"]["categories"].get("IN_AADHAAR") == 1
    assert embedder.calls == []  # nothing sent to the embedding provider before the decision
    refused = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "confirm"}, headers={"X-Document-Scope": SCOPE_A})
    assert refused.status_code == 422 and embedder.calls == []  # block/redact-level content cannot be confirmed as-is


def test_redacting_a_document_removes_the_value_from_stored_text_embeddings_and_passages():
    client, store, embedder, provider = build()
    doc = upload(client, doc_text(f"Aadhaar {AADHAAR_VALID_START} mail {EMAIL}")).json()
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert AADHAAR_VALID_START not in sent and EMAIL not in sent
    assert "[IN_AADHAAR]" in sent and "[EMAIL_ADDRESS]" in sent
    stored = "\n".join(p.text for p in store.pages_of(doc["id"])) if hasattr(store, "pages_of") else sent
    assert AADHAAR_VALID_START not in stored and EMAIL not in stored


def test_document_scanner_failure_fails_closed_and_nothing_is_embedded(monkeypatch):
    client, store, embedder, provider = build()
    monkeypatch.setattr(client.app.state.privacy.detector, "detect", lambda text: (_ for _ in ()).throw(RuntimeError("boom")))
    doc = upload(client, doc_text("nothing special")).json()
    assert doc["status"] == "failed" and doc["error_code"] == "privacy_engine_unavailable"
    assert embedder.calls == []


def test_document_with_leading_one_number_now_stops_for_review_and_is_redacted_before_embedding():
    client, store, embedder, provider = build()
    neutral = f"the quarterly report is attached. reference value: {AADHAAR_LEADING_ONE}. thanks for reading this note.".encode()
    doc = upload(client, neutral).json()
    assert doc["status"] == "needs_review" and doc["privacy"]["required_action"] == "redact"
    assert embedder.calls == []
    done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
    assert done["status"] == "ready"
    sent = "\n".join(embedder.texts("document"))
    assert "[IN_AADHAAR]" in sent and "1234" not in sent and "9012" not in sent


def test_document_value_split_across_pdf_pages_is_now_found():
    """Was a documented gap (each page scanned alone). Phase 3.6: adjacent pages are also scanned at their boundary.
    The full matrix lives in tests/test_cross_page.py."""
    from tests.doc_fakes import make_pdf

    client, store, embedder, provider = build()
    page1 = "Contact sheet page one. The registered identifier begins 2345 6789"
    page2 = "0123 and ends here. This is the end of the synthetic contact sheet document."
    doc = upload(client, make_pdf([page1, page2]), "sheet.pdf", mime="application/pdf").json()
    assert doc["status"] == "needs_review" and doc["privacy"]["categories"] == {"IN_AADHAAR": 1}
    assert embedder.calls == []
