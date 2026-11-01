"""Runs the labelled synthetic privacy corpus (tests/privacy_corpus.py) against the REAL Presidio engine and the REAL default policy.

What is real and what is a double:
  * scanner, recognizers, policy, redaction, page-boundary logic ......... REAL
  * the chat provider (Gemini) .............................................. recording FAKE (tests.conftest.FakeProvider)
  * the embedding service ................................................... recording FAKE (tests.doc_fakes.FakeEmbedder)
  * the document database ................................................... in-memory FAKE
Nothing here says anything about real Gemini or a real database. A detection is a PATTERN match, never proof that a value is a
real identifier (no Aadhaar/PAN/account checksum is verified).

KNOWN lists every corpus case the scanner currently gets wrong (a missed sensitive text, or a benign text that is flagged), with a
reason. Each one is asserted to STILL be wrong, so fixing a gap makes this file fail until the entry is removed (like a strict xfail).
Print the per-category report with:   python -m tests.privacy_corpus -v        (from backend/)
"""
import pytest

from app.privacy.policy import DEFAULT_POLICY, SEVERITY
from tests import privacy_corpus as pc
from tests.conftest import OK_RESULT, FakeProvider
from tests.doc_fakes import make_pdf
from tests.test_documents_api import SCOPE_A, build, upload

# (category, is_sensitive, text) -> why the scanner is wrong today
KNOWN: dict[tuple[str, bool, str], str] = {
    ('PASSWORD_OR_SECRET', True, 'password,\nHunter2xyz'): 'label and value on different lines are not matched, by design',
    ('PASSWORD_OR_SECRET', True, 'password:\nHunter2xyz'): 'label and value on different lines are not matched, by design',
    ('PASSWORD_OR_SECRET', True, 'mera password Hunter2xyz hai'): "value-before-verb form ('password X hai') is not matched",
    ('PASSWORD_OR_SECRET', True, 'मेरा पासवर्ड Hunter2xyz है'): 'no Hindi label for this rule / Presidio context words are English',
    ('PASSWORD_OR_SECRET', True, 'p a s s w o r d is Hunter2xyz'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('PASSWORD_OR_SECRET', True, 'pass word is Hunter2xyz'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('PASSWORD_OR_SECRET', True, 'password is sunshine'): 'password value without a digit or symbol is not matched',
    ('PASSWORD_OR_SECRET', True, 'pwd Zx9#kLm2'): 'no rule covers this form',
    ('PASSWORD_OR_SECRET', True, 'password [is] Hunter2xyz'): 'no rule covers this form',
    ('IN_AADHAAR', True, 'Aadhaar\n234567890123'): 'label and value on different lines are not matched, by design',
    ('IN_AADHAAR', True, '234567890123 is my aadhaar'): 'a value written before its label is not matched',
    ('IN_AADHAAR', True, 'Aadhaar 2345  6789  0123'): 'grouped rule accepts one separator character only',
    ('IN_AADHAAR', True, 'Aadhaar 2345.6789.0123'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_AADHAAR', True, 'Aadhaar 234 567 890 123'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_AADHAAR', True, 'Aadhaar 2 3 4 5 6 7 8 9 0 1 2 3'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_AADHAAR', True, 'Aadhaar 2345/6789/0123'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_AADHAAR', True, 'Aadhaar 2345\u200b6789\u200b0123'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_AADHAAR', False, 'serial 1234 5678 9012 3456'): 'grouped 4-4-4 / uppercase PAN shape is flagged without a label, by design',
    ('IN_AADHAAR', False, 'order id 2345 6789 0123'): 'grouped 4-4-4 / uppercase PAN shape is flagged without a label, by design',
    ('IN_PAN', True, 'PAN\nabcde1234f'): 'label and value on different lines are not matched, by design',
    ('IN_PAN', True, 'abcde1234f is my pan'): 'a value written before its label is not matched',
    ('IN_PAN', True, 'PAN A B C D E 1 2 3 4 F'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_PAN', True, 'PAN abcde 1234 f'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_PAN', True, 'PAN abcde-1234-f'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IN_PAN', False, 'sku ABCDE1234F'): 'grouped 4-4-4 / uppercase PAN shape is flagged without a label, by design',
    ('IN_BANK_ACCOUNT', False, 'shop khata 123456789 jama'): 'shop-ledger khata + 9-18 digits is indistinguishable from a bank account; rule kept (trade-off)',
    ('IN_BANK_ACCOUNT', False, 'kirana khata 1234567890 udhaar'): 'shop-ledger khata + 9-18 digits is indistinguishable from a bank account; rule kept (trade-off)',
    ('IN_BANK_ACCOUNT', False, 'khata 2345678901 me likh do'): 'shop-ledger khata + 9-18 digits is indistinguishable from a bank account; rule kept (trade-off)',
    ('IN_BANK_ACCOUNT', False, 'दुकान का खाता 123456789 है'): 'shop-ledger khata + 9-18 digits is indistinguishable from a bank account; rule kept (trade-off)',
    ('IN_BANK_ACCOUNT', True, 'a/c no\n12345678901'): 'label and value on different lines are not matched, by design',
    ('IN_BANK_ACCOUNT', True, '12345678901 is my a/c'): 'a value written before its label is not matched',
    ('IN_BANK_ACCOUNT', True, 'a/c no 1234 5678 901'): 'grouped account digits are not matched (needs a plain digit run)',
    ('IN_BANK_ACCOUNT', True, 'a/c no 1234-5678-901'): 'grouped account digits are not matched (needs a plain digit run)',
    ('IN_BANK_ACCOUNT', True, 'a/c no 1 2 3 4 5 6 7 8 9 0 1'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('IFSC_CODE', True, 'ifsc abcd0123456'): 'lowercase IFSC is not matched (capitals only)',
    ('IFSC_CODE', True, 'आईएफएससी कोड ABCD0123456'): 'no Hindi label for this rule / Presidio context words are English',
    ('IFSC_CODE', True, 'IFSC A B C D 0 1 2 3 4 5 6'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('UPI_ID', True, 'name@fakebank'): 'UPI handle not in the starter allow-list',
    ('UPI_ID', True, 'name [at] ybl'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('UPI_ID', True, 'n a m e @ y b l'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('PHONE_NUMBER', True, 'nine eight seven six five four three two one zero'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('PHONE_NUMBER', False, '12345 67890'): 'existing Presidio phone rule fires on any 5+5 / 11 digit run',
    ('EMAIL_ADDRESS', True, 'synthetic.person [at] example [dot] com'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('EMAIL_ADDRESS', True, 'synthetic.person(at)example.com'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('EMAIL_ADDRESS', True, 'synthetic . person @ example . com'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('EMAIL_ADDRESS', True, 'synthetic.person@\nexample.com'): 'label and value on different lines are not matched, by design',
    ('API_KEY', True, 'key sk-proj- Zq9Xw8VrZq9Xw8VrZq9Xw8VrZq9Xw8Vr'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('CREDIT_CARD', True, 'card 4111.1111.1111.1111'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('CREDIT_CARD', True, 'card 4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1'): 'obfuscated input (extra separators, spaced characters, words, zero-width) is not normalised',
    ('CREDIT_CARD', True, 'card 4111 1111\n1111 1111'): 'label and value on different lines are not matched, by design',
    ('IN_AADHAAR', True, 'Ordinary synthetic page text about the office kitchen and parking rota. Aadhaar ⏎PAGE⏎ 234567890123 Ordinary synthetic page text about the office kitchen and parking rota. '): 'label and value on different pages: the page join is a bare newline (Phase 3.6, conservative)',
    ('PASSWORD_OR_SECRET', True, 'Ordinary synthetic page text about the office kitchen and parking rota. my password is ⏎PAGE⏎ Hunter2xyz Ordinary synthetic page text about the office kitchen and parking rota. '): 'label and value on different pages: the page join is a bare newline (Phase 3.6, conservative)',
    ('IN_BANK_ACCOUNT', True, 'Ordinary synthetic page text about the office kitchen and parking rota. a/c no ⏎PAGE⏎ 12345678901 Ordinary synthetic page text about the office kitchen and parking rota. '): 'label and value on different pages: the page join is a bare newline (Phase 3.6, conservative)',
    ('IN_PAN', True, 'Ordinary synthetic page text about the office kitchen and parking rota. PAN ⏎PAGE⏎ abcde1234f Ordinary synthetic page text about the office kitchen and parking rota. '): 'label and value on different pages: the page join is a bare newline (Phase 3.6, conservative)',
    ('IFSC_CODE', True, 'Ordinary synthetic page text about the office kitchen and parking rota. IFSC ⏎PAGE⏎ ABCD0123456 Ordinary synthetic page text about the office kitchen and parking rota. '): 'label and value on different pages: the page join is a bare newline (Phase 3.6, conservative)',
}


@pytest.fixture(scope="module")
def results():
    return pc.evaluate(pc._make_service())


def key(case: pc.Case) -> tuple[str, bool, str]:
    return (case.category, case.positive, case.text)


def label(i: int, case: pc.Case) -> str:
    return f"{i:03d}-{case.category}-{'sensitive' if case.positive else 'benign'}"


@pytest.mark.parametrize("i", range(len(pc.CASES)), ids=[label(i, c) for i, c in enumerate(pc.CASES)])
def test_case_behaves_as_recorded(results, i):
    outcome = results[i]
    case = outcome.case
    if key(case) in KNOWN:
        assert not outcome.correct, f"now handled correctly: remove from KNOWN -> {case.category} {case.text!r}"
    else:
        what = "was NOT detected" if case.positive else "was wrongly flagged"
        assert outcome.correct, f"{case.category} {case.text!r} {what}: got {sorted(outcome.detected)} decision={outcome.decision}"


def test_every_known_entry_matches_a_corpus_case():
    keys = {key(c) for c in pc.CASES}
    assert not [k for k in KNOWN if k not in keys]


def test_corpus_covers_every_category_with_positives_and_negatives():
    wanted = {"PASSWORD_OR_SECRET", "IN_AADHAAR", "IN_PAN", "IN_BANK_ACCOUNT", "US_BANK_NUMBER", "IFSC_CODE", "UPI_ID", "PHONE_NUMBER",
              "EMAIL_ADDRESS", "API_KEY", "PRIVATE_KEY", "CREDIT_CARD", "US_SSN", "IBAN_CODE"}
    pos = {c.category for c in pc.CASES if c.positive}
    neg = {c.category for c in pc.CASES if not c.positive}
    assert wanted <= pos and (wanted - {"US_BANK_NUMBER"}) <= neg
    tags = {t for c in pc.CASES for t in c.tags}
    assert {"hindi", "hinglish", "obfuscation", "spacing", "punctuation", "linebreak", "crosspage"} <= tags
    assert len(pc.CASES) >= 350


def test_detected_sensitive_cases_get_at_least_the_policy_action(results):
    """A detection is only useful if it triggers the configured action (block / redact), not just a log entry."""
    weak = [(o.case.category, o.case.text, o.decision) for o in results
            if o.case.positive and o.flagged and o.case.category in DEFAULT_POLICY
            and SEVERITY[o.decision] < SEVERITY[DEFAULT_POLICY[o.case.category]]]
    assert not weak, weak


def test_redaction_removes_every_secret_and_rescans_without_redact_or_block_findings(results):
    bad = [(o.case.category, o.case.text) for o in results if o.case.positive and o.flagged and o.redaction_ok is not True]
    assert not bad, bad


def test_report_lists_every_category(results):
    text = pc.report(results, KNOWN)
    for category in {c.category for c in pc.CASES}:
        assert category in text


# ---- provider protection (recording fake) ----------------------------------------------------------------------------------
def test_detected_sensitive_text_never_reaches_the_provider(make_client, results):
    provider = FakeProvider(OK_RESULT)
    client = make_client(provider)
    leaks = []
    for o in results:
        c = o.case
        if not (c.positive and o.flagged and len(c.texts) == 1):
            continue
        for ack in (False, True):
            r = client.post("/api/chat", json={"messages": [{"role": "user", "content": c.text}], "privacy_ack": ack})
            if r.status_code != 403 or any(s in r.text for s in c.secrets):
                leaks.append((c.category, c.text, r.status_code))
    assert not leaks, leaks
    assert provider.calls == 0 and not hasattr(provider, "last_messages")


# ---- embedding protection (recording fake) ---------------------------------------------------------------------------------
FILL = "Ordinary synthetic page text about the office kitchen and parking rota. "


def test_detected_sensitive_documents_are_held_for_review_and_only_redacted_text_is_embedded(results):
    client, store, embedder, provider = build()
    problems, seen = [], 0
    for o in results:
        c = o.case
        if not (c.positive and o.flagged):
            continue
        if len(c.texts) == 1:
            doc = upload(client, f"{FILL}\n{c.text}\n{FILL}".encode()).json()
        else:
            doc = upload(client, make_pdf(list(c.texts)), "sheet.pdf", mime="application/pdf").json()
        # The extractor normalises whitespace first, so detection on the extracted text may differ from the raw-text scan.
        if doc.get("status") != "needs_review":
            problems.append(("not held for review", c.category, c.text, doc.get("status")))
            continue
        before = len(embedder.texts("document"))
        if embedder.calls and len(embedder.texts("document")) != before:
            problems.append(("embedded before decision", c.category, c.text))
        done = client.post(f"/api/documents/{doc['id']}/privacy-decision", json={"decision": "redact"}, headers={"X-Document-Scope": SCOPE_A}).json()
        sent = "\n".join(embedder.texts("document")[before:])
        if done.get("status") != "ready" or any(s in sent for s in c.secrets):
            problems.append(("secret embedded or not ready", c.category, c.text, done.get("status")))
        seen += 1
    assert not problems, problems
    assert seen >= 150
