"""Custom regex rules that complement Presidio's built-in recognizers.

Each rule is a Presidio PatternRecognizer, so its findings merge with the built-in ones.
All matching happens locally; no text ever leaves the backend during a scan.
"""
import re

from presidio_analyzer import Pattern, PatternRecognizer

# Case-sensitive: token prefixes such as "AKIA" or "ghp_" are exact.
_CASE_SENSITIVE = re.DOTALL | re.MULTILINE
_CASE_INSENSITIVE = re.DOTALL | re.MULTILINE | re.IGNORECASE


def _rule(
    entity: str, patterns: list[tuple[str, str, float]], flags: int = _CASE_INSENSITIVE, context: list[str] | None = None
) -> PatternRecognizer:
    return PatternRecognizer(
        supported_entity=entity,
        patterns=[Pattern(name, regex, score) for name, regex, score in patterns],
        context=context,
        supported_language="en",
        global_regex_flags=flags,
        name=f"Custom{entity.title().replace('_', '')}Recognizer",
    )


# UPI "handles" (the part after @). A STARTER allow-list of widely used handles, not the full NPCI registry and not verified
# against it: an unlisted handle is not detected (false negative by design), because the shape `name@word` alone would
# collide with emails, @-mentions and other text. Extend it deliberately, with a test per new entry.
_UPI_HANDLES = (
    "okhdfcbank", "okicici", "oksbi", "okaxis", "ybl", "ibl", "axl", "paytm", "apl", "upi", "sbi", "hdfcbank", "icici",
    "axisbank", "fbl", "rbl", "jio", "airtel", "kotak", "yesbank", "ptyes", "pthdfc", "ptsbi", "ptaxis", "freecharge",
    "ikwik", "pnb", "cnrb",
)


# Password values that are not secrets: a stop-word (optionally in <>, optionally followed by . , ; : ! ?) or a run of masking
# characters, each forming the whole value. Placed right where a password value starts, so only that exact token is skipped:
# "password: required" and "password: ********" are ignored, "password: required123" and "password: ****abc1" are not.
_NOT_A_PASSWORD = (
    r"(?!<?(?:required|optional|mandatory|incorrect|invalid|expired|missing|empty|hidden|unknown|click)>?[.,;:!?]*(?:[\s\"']|$))"
    r"(?![*•x#.\-_]+(?:[\s\"']|$))"
)


def build_custom_recognizers() -> list[PatternRecognizer]:
    return [
        _rule(
            "API_KEY",
            [
                ("openai_style", r"\bsk-(?:proj-|live-|ant-)?[A-Za-z0-9_\-]{20,}", 0.95),
                ("google", r"\bAIza[0-9A-Za-z_\-]{35}\b", 0.95),
                ("aws_access_key", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b", 0.95),
                ("github", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b", 0.95),
                ("slack", r"\bxox[baprs]-[A-Za-z0-9\-]{10,}", 0.9),
                ("stripe", r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b", 0.95),
                ("jwt", r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}", 0.9),
                ("bearer", r"\bBearer\s+[A-Za-z0-9._~+/\-]{20,}=*", 0.85),
            ],
            _CASE_SENSITIVE,
        ),
        _rule(
            "PRIVATE_KEY",
            [("pem", r"-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*$)", 0.99)],
        ),
        _rule(
            "PASSWORD_OR_SECRET",
            [
                (
                    "assignment",
                    r"\b(?:password|passwd|pwd|passphrase|secret|client[_\-\s]?secret|api[_\-\s]?key|access[_\-\s]?token|auth[_\-\s]?token"
                    r"|पासवर्ड|पासकोड)\b"
                    r"[ \t]*[:=][ \t]*[\"']?(?!\[)" + _NOT_A_PASSWORD + r"[^\s\"']{4,}",
                    0.85,
                ),
                (
                    # Prose: "my password is Hunter2xyz", "passcode was Blue7Tiger!", "Password: is Zx9#kLm2". The value must be 6+
                    # characters with a digit or a symbol, which keeps sentences such as "password is required" or
                    # "password is case-sensitive" out. An all-letter password ("password is sunshine") is not detected.
                    "prose",
                    # Hindi/Hinglish: the keyword पासवर्ड/पासकोड and the verbs hai/है/था ("mera password hai X") are accepted too.
                    r"\b(?:password|passwd|pwd|passcode|passphrase|पासवर्ड|पासकोड)\b"
                    r"(?:[ \t]*[:=][ \t]*(?:(?:is|was|hai|है|था)[ \t]+)?|[ \t]+(?:is|was|hai|है|था)[ \t]*[:=]?[ \t]*)"
                    r"[\"']?(?!\[)" + _NOT_A_PASSWORD + r"(?=[^\s\"']*[\d!@#$%^&*_+~])[^\s\"']{6,}",
                    0.85,
                ),
            ],
        ),
        _rule(
            "EMAIL_ADDRESS",
            [("email", r"(?<![\w.+\-])[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b", 0.9)],
        ),
        _rule(
            "PHONE_NUMBER",
            [
                ("international", r"(?<![\w+])\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?(?:[\s.\-]?\d{2,5}){2,4}(?!\d)", 0.7),
                ("us_format", r"(?<!\d)(?:\(\d{3}\)\s?|\d{3}[\s.\-])\d{3}[\s.\-]\d{4}(?!\d)", 0.65),
                ("india_mobile", r"(?<![\d.])[6-9]\d{4}[\s\-]?\d{5}(?![\d.])", 0.6),
            ],
        ),
        _rule(
            "IN_AADHAAR",
            # Only the printed 4-4-4 grouping, to avoid flagging arbitrary 12-digit numbers. Any first digit: this flags a
            # POSSIBLE sensitive identifier, it does not claim the number is a valid Aadhaar (real ones start with 2-9, but
            # people type placeholders and typos, and a 12-digit grouped number is worth a review either way).
            [
                # Not when all three groups are years 1900-2099 ("FY 2021-2022-2023", a table of years): a random 12-digit
                # number is almost never three years. One or two year-like groups ("2021 5678 9012") are still flagged.
                (
                    "grouped",
                    r"(?<!\d)(?!(?:19|20)\d\d[\s\-](?:19|20)\d\d[\s\-](?:19|20)\d\d(?!\d))\d{4}[\s\-]\d{4}[\s\-]\d{4}(?!\d)",
                    0.6,
                ),
                # Ungrouped 12 digits ONLY directly after an identity label (Aadhaar/Aadhar/UID/UIDAI, then optional "card",
                # "number", "no.", "id", "is", ":" ...). The label is the only evidence: no checksum is verified, and a number
                # before its label or on another line is not matched. A bare 12-digit run is never flagged.
                (
                    "labelled_ungrouped",
                    # Hindi/Hinglish labels (आधार, "aadhaar card hai", "संख्या", "नंबर", "क्रमांक") work the same way.
                    r"(?<!\w)(?:aadhaar|aadhar|adhaar|uidai|uid|आधार)(?!\w)[ \t:#=.\-]*"
                    r"(?:(?:card|number|num|no|id|is|was|hai|कार्ड|संख्या|नंबर|क्रमांक|है)(?!\w)[ \t:#=.\-]*){0,3}"
                    r"(?<!\d)\d{12}(?!\d)",
                    0.85,
                ),
            ],
        ),
        _rule(
            "IN_PAN",
            [
                # Uppercase shape alone (unchanged).
                ("pan", r"\b[A-Z]{5}\d{4}[A-Z]\b", 0.6),
                # Any case, but ONLY directly after "PAN" / "permanent account number|no" (+ optional "card", "number", "no.",
                # "is", ":" ...) on the same line. A lowercase 10-character code without that label is not matched. The label
                # is a lookbehind (Presidio compiles with the `regex` module, which allows variable length), so the finding
                # covers only the value, like the uppercase rule.
                (
                    "labelled_any_case",
                    # Hindi/Hinglish: पैन, कार्ड, नंबर, संख्या, hai/है accepted in the same positions.
                    r"(?i:(?<=(?<!\w)(?:pan|पैन|permanent[ \t]+account[ \t]+(?:number|no))(?!\w)[ \t:#=.\-]*"
                    r"(?:(?:card|number|num|no|id|is|was|hai|कार्ड|नंबर|संख्या|है)(?!\w)[ \t:#=.\-]*){0,3})"
                    r"(?<![a-z\d])[a-z]{5}\d{4}[a-z](?![a-z\d]))",
                    0.85,
                ),
            ],
            _CASE_SENSITIVE,
        ),
        _rule(
            "IFSC_CODE",
            # 4 capital letters, a literal 0, then 6 capital letters/digits. A matching shape does NOT make it an IFSC (serial
            # numbers and SKUs look the same), so the shape alone scores BELOW the minimum and is only reported when an IFSC
            # context word comes right before it (Presidio's context enhancer) or the word "IFSC" follows on the same line.
            # Capitals only: lowercase is not matched yet (a reviewed follow-up).
            [
                ("shape_needs_context", r"\b[A-Z]{4}0[A-Z0-9]{6}\b", 0.35),
                ("label_follows", r"\b[A-Z]{4}0[A-Z0-9]{6}\b(?=[^\n]{0,40}?(?i:\bifsc\b))", 0.7),
            ],
            _CASE_SENSITIVE,
            context=["ifsc", "bank", "branch", "neft", "rtgs", "imps"],
        ),
        _rule(
            "IN_BANK_ACCOUNT",
            # PATTERN match only, never a verified account: a banking label (a/c, acct, account, optionally followed by
            # no/number/num/#, is/was, ":" or "-") directly before 9-18 digits. There is no checksum for Indian account
            # numbers, so the label is the only evidence; a bare digit run is never flagged. The label is a lookbehind
            # (the `regex` module allows variable length), so the finding covers only the digits. Not matched: a number before
            # its label, a label on another line, decimals ("1234567890.50"), 8 or fewer digits (the built-in US_BANK_NUMBER
            # rule still handles labelled runs of 8-17 digits) and 19+ digits.
            [(
                "labelled_digits",
                # Hindi/Hinglish: खाता/खाते/khata as the label; संख्या/नंबर/क्रमांक/sankhya as the number word; hai/है as the verb.
                r"(?i:(?<=(?<!\w)(?:a/c|acct?|account|खाता|खाते|khata)\.?"
                r"(?:[ \t]*(?:no|number|num|sankhya|संख्या|नंबर|क्रमांक)(?!\w)\.?|[ \t]*\#)?"
                r"(?:[ \t]*(?:is|was|hai|है)(?!\w))?[ \t]*[:\-=]?[ \t]*)"
                r"(?<![\d.,])\d{9,18}(?!\d|[.,]\d))",
                0.85,
            )],
        ),
        _rule(
            "UPI_ID",
            # handle@<known UPI suffix>. The last lookahead leaves "name@ybl.com" to the email rule.
            [(
                "known_handle",
                r"(?<![\w.\-@])[A-Za-z0-9][A-Za-z0-9._\-]{1,63}@(?:" + "|".join(sorted(_UPI_HANDLES, key=len, reverse=True)) + r")\b(?!\.[A-Za-z])",
                0.75,
            )],
        ),
    ]
