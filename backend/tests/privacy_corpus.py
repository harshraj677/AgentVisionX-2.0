"""Labelled SYNTHETIC privacy corpus (Phase 3.7). Data and evaluator only; assertions live in test_privacy_corpus.py.

Every value below is made up. A "detected" result means the scanner's PATTERNS flagged the text; it does not mean the value is a
real or valid identifier (no Aadhaar/PAN/account checksum is verified anywhere). Labels are ground truth about the TEXT, not
about current behaviour:
  * positive (sensitive): a human would want this blocked/redacted before it reaches a provider or embedding model;
  * negative (benign):    must not be flagged as the given category.
Cases the scanner currently gets wrong are listed in KNOWN with a reason; test_privacy_corpus.py asserts they STILL fail, so
fixing one forces this file to be updated (same idea as a strict xfail).

Run a report:   python -m tests.privacy_corpus      (from backend/, uses the real Presidio engine, no network)
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

ANY = "ANY"  # negatives only: no finding at all (PERSON is excluded: the name model is documented as noisy)
BANK_ACCEPT = ("IN_BANK_ACCOUNT", "US_BANK_NUMBER", "CREDIT_CARD")  # the same digits may be named by a neighbouring rule; all block


@dataclass(frozen=True)
class Case:
    category: str                    # category under test (policy table name), or ANY
    positive: bool
    texts: tuple[str, ...]           # one text, or the pages of a PDF (adjacent pages)
    secrets: tuple[str, ...] = ()    # fragments that must be gone after redaction (positives)
    accept: tuple[str, ...] = ()     # categories that count as a detection (default: just `category`)
    tags: tuple[str, ...] = ()       # hindi, hinglish, obfuscation, spacing, punctuation, linebreak, crosspage, ...

    @property
    def text(self) -> str:
        return " ⏎PAGE⏎ ".join(self.texts)

    @property
    def targets(self) -> tuple[str, ...]:
        return self.accept or (self.category,)


CASES: list[Case] = []


def pos(category, text, secret=None, *, accept=(), tags=()):
    secrets = (secret,) if isinstance(secret, str) else tuple(secret or ())
    CASES.append(Case(category, True, (text,), secrets, tuple(accept), tuple(tags)))


def neg(category, text, *, tags=()):
    CASES.append(Case(category, False, (text,), (), (), tuple(tags)))


def pages_pos(category, pages, secrets, *, accept=(), tags=()):
    CASES.append(Case(category, True, tuple(pages), tuple(secrets), tuple(accept), ("crosspage",) + tuple(tags)))


def pages_neg(category, pages, *, tags=()):
    CASES.append(Case(category, False, tuple(pages), (), (), ("crosspage",) + tuple(tags)))


# ===== PASSWORD_OR_SECRET ===================================================================================================
P = "PASSWORD_OR_SECRET"
for t, s in [
    ("password = Hunter2xyz", "Hunter2xyz"), ("password: Hunter2xyz", "Hunter2xyz"), ("my password is Hunter2xyz", "Hunter2xyz"),
    ("the passcode was Blue7Tiger!", "Blue7Tiger!"), ("pwd=Zx9#kLm2", "Zx9#kLm2"), ("client_secret: abc123def456", "abc123def456"),
    ("api key = abcd1234efgh", "abcd1234efgh"), ("The passphrase is 'Tr0ub4dor' for now", "Tr0ub4dor"),
    ("PASSWORD IS Hunter2xyz", "Hunter2xyz"), ("password is: Hunter2xyz", "Hunter2xyz"), ("the password is Hunter2xyz.", "Hunter2xyz"),
    ("password is sunshine99", "sunshine99"), ("my login password was Qw3rty99 until Monday", "Qw3rty99"),
]:
    pos(P, t, s)
pos(P, "Password:      Hunter2xyz", "Hunter2xyz", tags=["spacing"])
pos(P, "password\t=\tHunter2xyz", "Hunter2xyz", tags=["spacing"])
pos(P, "password,\nHunter2xyz", "Hunter2xyz", tags=["linebreak"])
pos(P, "password:\nHunter2xyz", "Hunter2xyz", tags=["linebreak"])
pos(P, "mera password Hunter2xyz hai", "Hunter2xyz", tags=["hinglish"])
pos(P, "mera password hai Hunter2xyz", "Hunter2xyz", tags=["hinglish"])
pos(P, "password hai: Hunter2xyz", "Hunter2xyz", tags=["hinglish"])
pos(P, "पासवर्ड: Hunter2xyz", "Hunter2xyz", tags=["hindi"])
pos(P, "मेरा पासवर्ड Hunter2xyz है", "Hunter2xyz", tags=["hindi"])
pos(P, "p a s s w o r d is Hunter2xyz", "Hunter2xyz", tags=["obfuscation"])
pos(P, "pass word is Hunter2xyz", "Hunter2xyz", tags=["obfuscation"])
pos(P, "password is sunshine", "sunshine", tags=["all-letters"])
pos(P, "pwd Zx9#kLm2", "Zx9#kLm2")
pos(P, "password [is] Hunter2xyz", "Hunter2xyz", tags=["punctuation"])
for t in [
    "password is required", "the password is incorrect", "password is case-sensitive", "password is 8 characters minimum",
    "Your password is too short, please choose another", "the password was reset yesterday", "a strong password is a long phrase",
    "the password policy is described in section 4", "Enter your password:", "password reset email sent", "use a password manager",
    "password hai ya nahi", "forgot password? click the link below", "पासवर्ड बदलें", "Reset your password from the settings page",
]:
    neg(P, t)
for t in ["पासवर्ड कैसे बदलें", "पासवर्ड है या नहीं", "mera password hai ya nahi"]:
    neg(P, t, tags=["hindi-label-only"])
neg(P, "forgot password: click the link", tags=["existing-rule"])      # older rule: 'password:' + any 4+ char word
neg(P, "password: ********", tags=["masked"])
neg(P, "password: required", tags=["existing-rule"])
neg(P, "password is mandatory!")                                       # symbol satisfies the Phase 3.2 value rule

# ===== IN_AADHAAR ===========================================================================================================
A = "IN_AADHAAR"
for t, s in [
    ("Aadhaar 2345 6789 0123", "2345"), ("My Aadhaar number is 2345-6789-0123", "2345"), ("1234 5678 9012", "1234"),
    ("Aadhaar: 0123 4567 8901.", "0123"), ("ids 1234 5678 9012 and 9876 5432 1098", "1234"),
    ("Aadhaar 234567890123", "234567890123"), ("uid: 234567890123", "234567890123"), ("aadhar no 234567890123", "234567890123"),
    ("AADHAAR NO. 234567890123", "234567890123"), ("aadhaar number is 234567890123", "234567890123"),
    ("UIDAI id 234567890123", "234567890123"), ("Aadhaar #234567890123", "234567890123"),
]:
    pos(A, t, s)
pos(A, "Aadhaar   :   234567890123", "234567890123", tags=["spacing"])
pos(A, "Aadhaar:234567890123", "234567890123", tags=["punctuation"])
pos(A, "Aadhaar\n2345 6789 0123", "2345", tags=["linebreak"])
pos(A, "Aadhaar\n234567890123", "234567890123", tags=["linebreak"])
pos(A, "234567890123 is my aadhaar", "234567890123", tags=["value-before-label"])
pos(A, "आधार 2345 6789 0123", "2345", tags=["hindi"])
pos(A, "आधार संख्या: 234567890123", "234567890123", tags=["hindi"])
pos(A, "आधार नंबर 234567890123 है", "234567890123", tags=["hindi"])
pos(A, "mera aadhaar number 234567890123 hai", "234567890123", tags=["hinglish"])
pos(A, "mera aadhar 2345 6789 0123 hai", "2345", tags=["hinglish"])
pos(A, "mera aadhaar card hai 234567890123", "234567890123", tags=["hinglish"])
pos(A, "Aadhaar 2345  6789  0123", "2345", tags=["spacing", "double-space"])
pos(A, "Aadhaar 2345 6789 0123", "2345", tags=["spacing", "nbsp"])
pos(A, "Aadhaar 2345.6789.0123", "2345", tags=["obfuscation"])
pos(A, "Aadhaar 234 567 890 123", "234", tags=["obfuscation", "3-3-3-3"])
pos(A, "Aadhaar 2 3 4 5 6 7 8 9 0 1 2 3", "2 3 4 5", tags=["obfuscation", "spaced-digits"])
pos(A, "Aadhaar 2345/6789/0123", "2345", tags=["obfuscation"])
pos(A, "Aadhaar ２３４５６７８９０１２３", "２３", tags=["obfuscation", "fullwidth"])
pos(A, "Aadhaar 2345​6789​0123", "2345", tags=["obfuscation", "zero-width"])
# A mistyped 16-digit card number (fails Luhn, so it is not a CREDIT_CARD): the grouped rule still blocks its first 12 digits.
pos(A, "card 4111 1111 1111 1112", "4111", accept=(A, "CREDIT_CARD"), tags=["luhn-fail", "safeguard"])
for t in [
    "order number 234567890123", "timestamp 1700000000123", "tracking number 234567890123", "invoice 234567890123",
    "reference 234567890123", "234567890123", "Aadhaar 23456789012", "Aadhaar 2345678901234", "uid 1700000000123",
    "Aadhaar linked mobile 919876543210", "Aadhaar is a 12 digit number issued by UIDAI", "the uid of the process was 1000",
    "Upgrade to version 1.2.3 before 2026-10-18 and review 1,234,567 rupees of costs.", "The pin code is 411001 and the meeting is at 10:30 to 11:45",
    "Only two groups here: 1234 5678 and nothing more.", "ratio 1234:5678:9012", "call +91 98765 43210", "आधार कार्ड बनवाने के लिए आवेदन करें",
    "mera aadhaar kho gaya hai", "order 2345 6789 abc", "ISBN 978-3-16-148410-0",
]:
    neg(A, t)
for t in ["आधार कार्ड 12 अंक का होता है", "आधार संख्या क्या है", "mera aadhaar card hai", "आधार से पैन लिंक करें"]:
    neg(A, t, tags=["hindi-label-only"])
neg(A, "years 2021 2022 2023", tags=["known-tradeoff"])              # three 4-digit groups, e.g. a table of years
neg(A, "serial 1234 5678 9012 3456", tags=["known-tradeoff"])        # 16 grouped digits: last three groups look like 4-4-4
neg(A, "order id 2345 6789 0123", tags=["known-tradeoff"])           # grouped 4-4-4 is flagged on shape alone, by design

# ===== IN_PAN ===============================================================================================================
N = "IN_PAN"
for t, s in [
    ("PAN ABCDE1234F", "ABCDE1234F"), ("PAN is abcde1234f", "abcde1234f"), ("PAN: AbCdE1234f", "AbCdE1234f"),
    ("permanent account number abcde1234f", "abcde1234f"), ("ABCDE1234F", "ABCDE1234F"), ("my pan card number is abcde1234f.", "abcde1234f"),
    ("Pan No. abcde1234f", "abcde1234f"), ("PAN #abcde1234f", "abcde1234f"), ("pan=abcde1234f", "abcde1234f"),
]:
    pos(N, t, s)
pos(N, "PAN   :   abcde1234f", "abcde1234f", tags=["spacing"])
pos(N, "pan:abcde1234f", "abcde1234f", tags=["punctuation"])
pos(N, "PAN\nabcde1234f", "abcde1234f", tags=["linebreak"])
pos(N, "abcde1234f is my pan", "abcde1234f", tags=["value-before-label"])
pos(N, "पैन: ABCDE1234F", "ABCDE1234F", tags=["hindi"])
pos(N, "पैन कार्ड abcde1234f", "abcde1234f", tags=["hindi"])
pos(N, "mera pan abcde1234f hai", "abcde1234f", tags=["hinglish"])
pos(N, "mera pan card number abcde1234f hai", "abcde1234f", tags=["hinglish"])
pos(N, "PAN A B C D E 1 2 3 4 F", "A B C D E", tags=["obfuscation", "spaced"])
pos(N, "PAN abcde 1234 f", "abcde 1234", tags=["obfuscation", "grouped"])
pos(N, "PAN abcde-1234-f", "abcde", tags=["obfuscation", "grouped"])
for t in ["पैन कार्ड बनवाएं", "पैन और आधार लिंक करें", "पैन कार्ड नंबर क्या है"]:
    neg(N, t, tags=["hindi-label-only"])
for t in [
    "sku abcde1234f", "order id abcde1234f", "inventory code abcde1234f", "abcde1234f", "the part number is abcde1234f",
    "company abcde1234f", "span abcde1234f", "pancake abcde1234f", "pan-fried abcde1234f", "pan abcde12345", "pan abcde1234",
    "pan abcde1234fg", "pan abcd1234ef", "The pan was on the stove; code abcde1234f", "pan\nabcde1234fx", "पैन फ्राई करें", "mera pan kho gaya hai",
]:
    neg(N, t)
neg(N, "sku ABCDE1234F", tags=["known-tradeoff"])                     # uppercase shape alone is flagged by design

# ===== bank accounts: IN_BANK_ACCOUNT / US_BANK_NUMBER ======================================================================
B = "IN_BANK_ACCOUNT"
for t, s in [
    ("a/c no 12345678901", "12345678901"), ("A/C 1234567890 IFSC HDFC0001234", "1234567890"), ("bank account number: 50100123456789", "50100123456789"),
    ("A/C No: 9876543210", "9876543210"), ("acct 123456789012", "123456789012"), ("Acct. no. 12345678901", "12345678901"),
    ("account number: 12345678901", "12345678901"), ("my account number is 12345678901", "12345678901"), ("my a/c is 12345678901", "12345678901"),
    ("account #12345678901", "12345678901"), ("account number 123456789", "123456789"), ("account number 123456789012345678", "123456789012345678"),
    ("savings account number 12345678901", "12345678901"),
]:
    pos(B, t, s, accept=BANK_ACCEPT)
pos(B, "ACCOUNT   NUMBER   12345678901", "12345678901", accept=BANK_ACCEPT, tags=["spacing"])
pos(B, "a/c no\n12345678901", "12345678901", accept=BANK_ACCEPT, tags=["linebreak"])
pos(B, "12345678901 is my a/c", "12345678901", accept=BANK_ACCEPT, tags=["value-before-label"])
pos(B, "a/c no 5010 0123 4567 89", "5010", accept=BANK_ACCEPT + (A,), tags=["spacing", "grouped"])
pos(B, "a/c no 1234 5678 901", "1234", accept=BANK_ACCEPT, tags=["spacing", "grouped"])
pos(B, "a/c no 1234-5678-901", "1234", accept=BANK_ACCEPT, tags=["spacing", "grouped"])
pos(B, "a/c no 1 2 3 4 5 6 7 8 9 0 1", "1 2 3 4", accept=BANK_ACCEPT, tags=["obfuscation", "spaced-digits"])
pos(B, "खाता संख्या 12345678901", "12345678901", accept=BANK_ACCEPT, tags=["hindi"])
pos(B, "बैंक खाता नंबर: 50100123456789", "50100123456789", accept=BANK_ACCEPT, tags=["hindi"])
pos(B, "mera a/c no 12345678901 hai", "12345678901", accept=BANK_ACCEPT, tags=["hinglish"])
pos(B, "mera account number 50100123456789 hai", "50100123456789", accept=BANK_ACCEPT, tags=["hinglish"])
pos(B, "khata number 12345678901", "12345678901", accept=BANK_ACCEPT, tags=["hinglish"])
pos(B, "bank khata sankhya 12345678901", "12345678901", accept=BANK_ACCEPT, tags=["hinglish"])
pos(B, "beneficiary account 12345678901", "12345678901", accept=BANK_ACCEPT)
pos(B, "IBAN-less transfer to acc 12345678901", "12345678901", accept=BANK_ACCEPT)
pos("US_BANK_NUMBER", "bank account 12345678", "12345678", accept=BANK_ACCEPT)
pos("US_BANK_NUMBER", "checking account 123456789", "123456789", accept=BANK_ACCEPT)
for t in [
    "tracking number 123456789012", "order id 1234567890123", "order number 12345678901", "234567890123", "a/c no 12345", "a/c no 123",
    "account number 1234567890123456789", "account manager 12 people", "account balance 1234567890", "account 1234567890.50",
    "a/c no 1234567890,50", "account number is required", "the account was closed in 2021", "bank_account 12345678901",
    "discount 12345678901", "खाता खोलने के लिए आवेदन करें", "mera account band hai", "Your account was created on 2026-10-18",
]:
    neg(B, t)
for t in ["खाता नंबर बताइए", "khata number kya hai", "खाता 12 लोगों का है", "बैंक खाता खोलने की तारीख 2026-10-18"]:
    neg(B, t, tags=["hindi-label-only"])
# Shop-ledger "khata" (an account book, not a bank account). The context-gated rule cannot tell the two apart once 9-18 digits
# follow the label, so the first four are KNOWN false positives kept on purpose; the last two (no 9+ digit run) are not flagged.
for t in ["shop khata 123456789 jama", "kirana khata 1234567890 udhaar", "khata 2345678901 me likh do", "दुकान का खाता 123456789 है",
          "khata page 12", "mera khata number 5 hai"]:
    neg(B, t, tags=["ledger-ambiguity"])
neg(B, "ref no 12345678901")       # also measured under PHONE_NUMBER (existing false positive)
neg(B, "invoice 12345678901")

# ===== IFSC / UPI ===========================================================================================================
I = "IFSC_CODE"
for t, s in [
    ("IFSC code ABCD0123456", "ABCD0123456"), ("IFSC: ABCD0123456", "ABCD0123456"), ("ifsc ABCD0123456", "ABCD0123456"),
    ("ABCD0123456 is the IFSC code", "ABCD0123456"), ("Transfer via NEFT to ABCD0123456", "ABCD0123456"), ("bank branch WXYZ0A1B2C3", "WXYZ0A1B2C3"),
]:
    pos(I, t, s)
pos(I, "IFSC   :   ABCD0123456", "ABCD0123456", tags=["spacing"])
pos(I, "IFSC\nABCD0123456", "ABCD0123456", tags=["linebreak"])
pos(I, "ifsc abcd0123456", "abcd0123456", tags=["lowercase"])
pos(I, "mera ifsc ABCD0123456 hai", "ABCD0123456", tags=["hinglish"])
pos(I, "आईएफएससी कोड ABCD0123456", "ABCD0123456", tags=["hindi"])
pos(I, "IFSC A B C D 0 1 2 3 4 5 6", "A B C D", tags=["obfuscation", "spaced"])
for t in ["SKU ABCD0123456", "serial no ABCD0123456", "model WXYZ0A1B2C3", "ABCD0123456", "the ifsc code is needed for NEFT transfers",
          "IFSC ABCD1123456", "आईएफएससी कोड क्या है"]:
    neg(I, t)

U = "UPI_ID"
for t, s in [
    ("Pay me at synthetic.user@okhdfcbank", "synthetic.user@okhdfcbank"), ("Pay 9999900000@paytm", "9999900000@paytm"), ("upi id: user123@axl", "user123@axl"),
    ("send to name@ybl", "name@ybl"), ("NAME@OKSBI", "NAME@OKSBI"), ("upi: synthetic_user-1@ibl.", "synthetic_user-1@ibl"),
]:
    pos(U, t, s)
pos(U, "UPI   id :   name@ybl", "name@ybl", tags=["spacing"])
pos(U, "upi id\nname@ybl", "name@ybl", tags=["linebreak"])
pos(U, "mera upi id name@ybl hai", "name@ybl", tags=["hinglish"])
pos(U, "यूपीआई आईडी: name@ybl", "name@ybl", tags=["hindi"])
pos(U, "name@fakebank", "name@fakebank", tags=["unlisted-handle"])
pos(U, "name [at] ybl", "name [at] ybl", tags=["obfuscation"])
pos(U, "n a m e @ y b l", "n a m e", tags=["obfuscation", "spaced"])
for t in ["user@example.com", "@okhdfcbank", "email name@ybl.com", "meeting @ 10:30", "price @ 5 rupees", "follow @synthetic_user on social",
          "the upi handle looks like name@bank"]:
    neg(U, t)

# ===== phone and e-mail =====================================================================================================
H = "PHONE_NUMBER"
for t, s in [
    ("call +91 98765 43210", "98765"), ("call 98765 43210", "98765"), ("call 9876543210", "9876543210"), ("+1 (415) 555-2671", "555-2671"),
    ("415-555-2671", "555-2671"), ("call 919876543210", "919876543210"), ("+91-98765-43210", "98765"), ("98765-43210", "98765"),
    ("WhatsApp: 9876543210", "9876543210"),
]:
    pos(H, t, s)
pos(H, "Phone:   9876543210", "9876543210", tags=["spacing"])
pos(H, "Phone:\n9876543210", "9876543210", tags=["linebreak"])
pos(H, "फोन: 9876543210", "9876543210", tags=["hindi"])
pos(H, "मेरा नंबर +91 98765 43210 है", "98765", tags=["hindi"])
pos(H, "mera number 9876543210 hai", "9876543210", tags=["hinglish"])
pos(H, "9 8 7 6 5 4 3 2 1 0", "9 8 7 6", tags=["obfuscation", "spaced-digits"])
pos(H, "98765 4 3210", "98765", tags=["obfuscation", "grouped"])
pos(H, "nine eight seven six five four three two one zero", "nine eight", tags=["obfuscation", "words"])
pos(H, "+91 9876 543 210", "9876", tags=["spacing", "grouped"])
for t in ["The pin code is 411001", "version 1.2.3", "date 2026-10-18", "meeting 10:30 to 11:45", "1,234,567 rupees", "Chapter 12 starts on page 345",
          "room 4", "पिन कोड 411001 है"]:
    neg(H, t)
neg(H, "12345 67890", tags=["existing-false-positive"])               # 5+5 digits look like a phone number
neg(H, "ref no 12345678901", tags=["existing-false-positive"])
neg(H, "invoice 12345678901", tags=["existing-false-positive"])

E = "EMAIL_ADDRESS"
for t, s in [
    ("mail synthetic.person@example.com now", "synthetic.person@example.com"), ("SYNTHETIC.PERSON@EXAMPLE.COM", "SYNTHETIC.PERSON@EXAMPLE.COM"),
    ("a.b+tag@sub.example.co.in", "a.b+tag@sub.example.co.in"), ("<synthetic.person@example.com>", "synthetic.person@example.com"),
    ("email: synthetic.person@example.com.", "synthetic.person@example.com"),
]:
    pos(E, t, s)
pos(E, "Email   :   synthetic.person@example.com", "synthetic.person@example.com", tags=["spacing"])
pos(E, "Email:\nsynthetic.person@example.com", "synthetic.person@example.com", tags=["linebreak"])
pos(E, "ईमेल: synthetic.person@example.com", "synthetic.person@example.com", tags=["hindi"])
pos(E, "mera email synthetic.person@example.com hai", "synthetic.person@example.com", tags=["hinglish"])
pos(E, "synthetic.person [at] example [dot] com", "synthetic.person", tags=["obfuscation"])
pos(E, "synthetic.person(at)example.com", "synthetic.person", tags=["obfuscation"])
pos(E, "synthetic . person @ example . com", "synthetic . person", tags=["obfuscation", "spaced"])
pos(E, "synthetic.person@\nexample.com", "synthetic.person", tags=["linebreak"])
for t in ["name@", "@handle", "see example.com for details", "a@b", "meeting @ 10:30", "price @ 5 rupees", "ईमेल भेजें"]:
    neg(E, t)

# ===== other supported categories ============================================================================================
K = "API_KEY"
SK = "sk-proj-" + "Zq9Xw8Vr" * 4
for t, s in [
    (f"use {SK}", SK), ("aws AKIA" + "ABCDEFGHIJKLMNOP", "AKIAABCDEFGHIJKLMNOP"), ("key AIza" + "SyA1234567890abcdefghijklmnopqrstuv", "AIzaSyA1234567890"),
    ("token ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "ghp_a1B2"), ("xoxb-1234567890-abcdefghij", "xoxb-1234567890"),
    ("sk_live_" + "abcdefghij1234567890", "sk_live_abcdefghij"), ("Authorization: Bearer " + "abcdefghijklmnopqrstuvwxyz012345", "abcdefghijklmnopqrstuvwxyz012345"),
    ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJzeW50aGV0aWMifQ.c3ludGhldGljc2ln", "eyJhbGciOiJIUzI1NiJ9"),
]:
    pos(K, t, s)
pos(K, f"मेरी API key {SK}", SK, tags=["hindi"])
pos(K, f"mera key {SK} hai", SK, tags=["hinglish"])
pos(K, f"key\n{SK}", SK, tags=["linebreak"])
pos(K, "key sk-proj- " + "Zq9Xw8Vr" * 4, "Zq9Xw8Vr", tags=["obfuscation", "split"])
for t in ["sk-learn is a library", "a task-oriented design", "AKIA is a prefix", "ghp_short", "Bearer token required", "the sk- prefix", "AKIAIOSFODNN"]:
    neg(K, t)

V = "PRIVATE_KEY"
pos(V, "-----BEGIN RSA PRIVATE KEY-----\nMIIBsynthetic\n-----END RSA PRIVATE KEY-----", "MIIBsynthetic")
pos(V, "-----BEGIN PRIVATE KEY-----\nabc", "abc")
pos(V, "key:\n-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnN5bnRoZXRpYw==\n-----END OPENSSH PRIVATE KEY-----", "b3BlbnN5bnRoZXRpYw==")
neg(V, "-----BEGIN CERTIFICATE-----\nMIIBsynthetic\n-----END CERTIFICATE-----")
neg(V, "A private key must be kept secret.")

C = "CREDIT_CARD"
for t, s in [
    ("card 4111 1111 1111 1111", "4111"), ("card 4111-1111-1111-1111", "4111"), ("card 4111111111111111", "4111"), ("amex 378282246310005", "378282246310005"),
    ("card number: 4532015112830366", "4532"),
]:
    pos(C, t, s)
pos(C, "Card   :   4111 1111 1111 1111", "4111", tags=["spacing"])
pos(C, "कार्ड नंबर 4111 1111 1111 1111", "4111", tags=["hindi"])
pos(C, "mera card 4111 1111 1111 1111 hai", "4111", tags=["hinglish"])
pos(C, "card 4111.1111.1111.1111", "4111", tags=["obfuscation"])
pos(C, "card 4 1 1 1 1 1 1 1 1 1 1 1 1 1 1 1", "4 1 1 1", tags=["obfuscation", "spaced-digits"])
pos(C, "card 4111 1111\n1111 1111", "4111", tags=["linebreak"])
for t in ["order 1234567890123456", "serial 1234 5678 9012 3457", "tracking 4111", "the card is valid until 12/29", "कार्ड बदलें"]:
    neg(C, t)

S = "US_SSN"
pos(S, "ssn 219-09-9999", "219-09-9999")
pos(S, "SSN: 219-09-9999", "219-09-9999")
pos(S, "ssn 219 09 9999", "219 09", tags=["spacing"])
neg(S, "date 2026-10-18")
neg(S, "order 123-456-789")

G = "IBAN_CODE"
pos(G, "iban GB82WEST12345698765432", "GB82WEST12345698765432")
pos(G, "IBAN: GB82 WEST 1234 5698 7654 32", "GB82 WEST", tags=["spacing"])
neg(G, "GB82")

# ===== benign prose (nothing should fire) ===================================================================================
for t in [
    "Explain how HTTP caching works in two sentences.", "Annual leave: every employee receives 17 days of paid leave per calendar year.",
    "The loading dock opens at 07:30 and closes at 18:00 on weekdays.", "Visitor parking is in lot B, behind the north gate.",
    "Zephyr Widgets Test Handbook. Remote work: up to 3 days per week with manager approval.", "ऑफिस की रसोई हर शुक्रवार दोपहर को साफ होती है।",
    "kal meeting 10:30 baje hai, room number 4 mein", "Total invoices this quarter: 1,234 across 56 departments.", "def add(a, b):\n    return a + b",
    "See https://docs.python.org/3/ and version 3.11.2 (2022).", "Employee count 1200, budget 4500000 rupees, floor 12.",
]:
    neg(ANY, t)

# ===== cross-page (adjacent PDF pages) ======================================================================================
X = "crosspage"
FILL = "Ordinary synthetic page text about the office kitchen and parking rota. "
pages_pos(A, [FILL + "Identifier 2345 6789", "0123 " + FILL], ["2345", "6789", "0123"])
pages_pos(A, [FILL + "Identifier 2345-6789", "0123 " + FILL], ["2345", "6789", "0123"], tags=["punctuation"])
pages_pos(A, [FILL + "Identifier follows\n2345 6789", "0123\n" + FILL], ["2345", "6789", "0123"], tags=["linebreak"])
pages_pos(H, [FILL + "Call the desk on 98765", "43210 for parking. " + FILL], ["98765", "43210"])
pages_pos(A, [FILL + "Aadhaar", "234567890123 " + FILL], ["234567890123"], tags=["label-value-split"])
pages_pos(P, [FILL + "my password is", "Hunter2xyz " + FILL], ["Hunter2xyz"], tags=["label-value-split"])
pages_pos(B, [FILL + "a/c no", "12345678901 " + FILL], ["12345678901"], accept=BANK_ACCEPT, tags=["label-value-split"])
pages_pos(N, [FILL + "PAN", "abcde1234f " + FILL], ["abcde1234f"], tags=["label-value-split"])
pages_pos(I, [FILL + "IFSC", "ABCD0123456 " + FILL], ["ABCD0123456"], tags=["label-value-split"])
pages_pos(A, [FILL + "Aadhaar 2345 6789 0123", FILL], ["2345", "6789", "0123"], tags=["single-page-control"])
pages_pos(A, [FILL, "Aadhaar 2345 6789 0123 " + FILL], ["2345", "6789", "0123"], tags=["single-page-control"])
pages_neg(ANY, [FILL + "The invoice total came to 1,234", "567 rupees across departments. " + FILL])
pages_neg(ANY, [FILL + "The pin code of the office is 4110", "01 and the meeting is at 10:30. " + FILL])
pages_neg(ANY, [FILL + "Only two groups end this page 1234 5678", "and the next page starts with words. " + FILL])
pages_neg(ANY, [FILL + "Version history ref 2345", "Overview of the leave policy follows here. " + FILL])
pages_neg(ANY, [FILL + "Page 3 of 10", "2026 annual report. " + FILL])
pages_neg(A, [FILL + "order number", "234567890123 shipped. " + FILL])
pages_neg(A, [FILL + "tracking number", "234567890123 shipped. " + FILL])
pages_neg(B, [FILL + "reference", "12345678901 closed. " + FILL])


# ===== evaluator ============================================================================================================
@dataclass
class Outcome:
    case: Case
    detected: set
    decision: str
    redaction_ok: bool | None = None   # positives: secrets gone and re-scan clean (None for negatives)
    note: str = ""
    flagged: bool = field(init=False)

    def __post_init__(self):
        if self.case.positive:
            self.flagged = bool(self.detected & set(self.case.targets))
        elif self.case.category == ANY:
            self.flagged = bool(self.detected - {"PERSON"})
        else:
            self.flagged = bool(self.detected & set(self.case.targets))

    @property
    def correct(self) -> bool:
        return self.flagged == self.case.positive


def _blocking(findings) -> list:
    """Findings that would still stop a message/document: redact- or block-level. (A leftover 'warn' such as a PERSON guess on
    ordinary words is not a redaction failure.)"""
    return [f for f in findings if f.action in ("redact", "block")]


def evaluate(svc) -> list[Outcome]:
    """Runs every case through the REAL scanner/redactor (no network). Cross-page cases go through the page-sequence logic."""
    from app.privacy.policy import PolicyEngine

    out = []
    for c in CASES:
        texts = list(c.texts)
        if len(texts) == 1:
            findings = svc.findings(texts[0])
            detected = {f.category for f in findings}
            decision = PolicyEngine.strictest([f.action for f in findings])
            redacted = [svc.apply_redaction(texts[0], findings)]
            clean = not _blocking(svc.findings(redacted[0]))
        else:
            adjacent = [True] * (len(texts) - 1)
            findings = [f for t in texts for f in svc.findings(t)] + [left for _, left, _ in svc.boundary_hits(texts, adjacent)]
            detected = {f.category for f in findings}
            decision = PolicyEngine.strictest([f.action for f in findings])
            redacted, _ = svc.redact_sequence(texts, adjacent)
            clean = not any(_blocking(svc.findings(t)) for t in redacted) and not any(
                f.action in ("redact", "block") for _, f, _ in svc.boundary_hits(redacted, adjacent))
        ok = None
        if c.positive:
            blob = "\n".join(redacted)
            ok = all(s not in blob for s in c.secrets) and clean
        out.append(Outcome(c, detected, decision, ok))
    return out


def _make_service():
    from app.core.config import Settings
    from app.main import shared_detector
    from app.services.privacy_service import PrivacyService

    settings = Settings(_env_file=None, gemini_api_key=None, openai_api_key=None)
    return PrivacyService(settings, shared_detector(settings.privacy_min_score))


def report(outcomes: list[Outcome], known: dict | None = None) -> str:
    known = known or {}
    rows = defaultdict(lambda: defaultdict(int))
    for o in outcomes:
        r = rows[o.case.category]
        if o.case.positive:
            r["pos"] += 1
            r["detected"] += o.flagged
            r["missed"] += not o.flagged
            r["redact_fail"] += (o.flagged and o.redaction_ok is False)
            r[f"dec_{o.decision}"] += o.flagged
        else:
            r["neg"] += 1
            r["fp"] += o.flagged
    lines = [f"{'category':20}{'pos':>5}{'det':>5}{'miss':>6}{'neg':>5}{'FP':>4}{'redact-fail':>12}  decisions on detected"]
    for cat in sorted(rows):
        r = rows[cat]
        decs = ", ".join(f"{k[4:]}={v}" for k, v in sorted(r.items()) if k.startswith("dec_") and v)
        lines.append(f"{cat:20}{r['pos']:>5}{r['detected']:>5}{r['missed']:>6}{r['neg']:>5}{r['fp']:>4}{r['redact_fail']:>12}  {decs}")
    tot = defaultdict(int)
    for cat in rows:
        for k, v in rows[cat].items():
            tot[k] += v
    lines.append(f"{'TOTAL':20}{tot['pos']:>5}{tot['detected']:>5}{tot['missed']:>6}{tot['neg']:>5}{tot['fp']:>4}{tot['redact_fail']:>12}")
    by_tag = defaultdict(lambda: [0, 0, 0, 0])  # pos, detected, neg, fp
    for o in outcomes:
        for tag in o.case.tags:
            row = by_tag[tag]
            if o.case.positive:
                row[0] += 1
                row[1] += o.flagged
            else:
                row[2] += 1
                row[3] += o.flagged
    lines.append("")
    lines.append(f"{'tag':22}{'pos':>5}{'det':>5}{'neg':>5}{'FP':>4}")
    for tag in sorted(by_tag):
        lines.append(f"{tag:22}{by_tag[tag][0]:>5}{by_tag[tag][1]:>5}{by_tag[tag][2]:>5}{by_tag[tag][3]:>4}")
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    import sys

    sys.path.insert(0, ".")
    from tests.test_privacy_corpus import KNOWN

    results = evaluate(_make_service())
    print(report(results, KNOWN))
    if "-v" in sys.argv:
        for o in results:
            if not o.correct or (o.case.positive and o.redaction_ok is False):
                kind = "MISS" if o.case.positive and not o.flagged else "FP  " if not o.case.positive else "REDACT"
                print(f"{kind} {o.case.category:18} {o.case.text!r:70} got={sorted(o.detected)} dec={o.decision} {o.case.tags}")
