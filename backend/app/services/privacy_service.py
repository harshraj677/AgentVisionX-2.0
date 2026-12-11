import asyncio
import logging
import re
from collections import Counter

from app.core.config import Settings
from app.core.errors import AppError
from app.privacy.detector import PrivacyDetector, RawFinding
from app.privacy.names import ORGANISATION_ENDINGS, find_names
from app.privacy.policy import SEVERITY, PolicyEngine
from app.privacy.technical_terms import is_technical_name
from app.schemas.chat import ChatMessage
from app.schemas.privacy import Finding, PrivacyRedactResponse, PrivacyScanResponse, PrivacySummary

logger = logging.getLogger("agentvision.privacy")

# Reference-context phone filter (see PrivacyService._drop_reference_numbers_read_as_phones).
_LOW_PHONE_SCORE = 0.4
_REFERENCE_BEFORE = re.compile(
    r"\b(?:ref|reference|invoice|order|tracking|txn|transaction|ticket|case|isbn|build|version|release|revision|commit|"
    r"artifact|serial|sku|batch|job|pipeline)\b"
    r"(?:[ \t]*(?:no|number|num|id)\b\.?|[ \t]*#)?(?:[ \t]+(?:is|was))?[ \t:#.\-]*$",
    re.IGNORECASE,
)
_INDIAN_MOBILE = re.compile(r"^(?:\+?91)?[6-9]\d{9}$")
# A value introduced as a software build or version is not a phone number, whatever the score, unless it is written
# like one: "+...", the 3-3-4 grouping, or an Indian mobile.
_SOFTWARE_BEFORE = re.compile(
    r"\b(?:build|version|release|revision|artifact)(?:[ \t]+(?:no\.?|number|num|id|tag))?(?:[ \t]+(?:is|was))?[ \t:#.=\-]*v?$",
    re.IGNORECASE)
_WRITTEN_AS_PHONE = re.compile(r"^\+|^\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}$")


class PrivacyService:
    """Scans text locally, applies the policy, and redacts. Never logs or returns sensitive values."""

    def __init__(self, settings: Settings, detector: PrivacyDetector | None = None):
        self._settings = settings
        self.detector = detector or PrivacyDetector(min_score=settings.privacy_min_score)
        self.policy = PolicyEngine(settings.privacy_policy, settings.privacy_default_action)

    # ---- core (synchronous, CPU-bound) -------------------------------------------------

    def _findings(self, text: str) -> list[Finding]:
        raw = self.detector.detect(text)
        raw = [r for r in raw if not (r.category == "PERSON" and (
            is_technical_name(text, r.start, r.end) or self._is_organisation(text[r.start:r.end])))]
        raw += [RawFinding("PERSON", start, end, 0.5) for start, end in find_names(text)]
        findings = self._drop_aadhaar_inside_iban(self._with_actions(raw))
        return self.merge_findings(self._drop_reference_numbers_read_as_phones(text, findings))

    @staticmethod
    def _is_organisation(span: str) -> bool:
        """"Southwind Labs" is not a person: the guessed name ENDS in a word only organisations end in."""
        words = re.findall(r"[^\W\d_]+", span.lower())
        return bool(words) and words[-1] in ORGANISATION_ENDINGS

    @staticmethod
    def _drop_reference_numbers_read_as_phones(text: str, findings: list[Finding]) -> list[Finding]:
        """Presidio's phone recognizer reads many 10-11 digit runs ("invoice 12345678901") as valid phone numbers at the
        minimum score 0.4. Such a LOW-confidence phone finding is dropped only when a reference word sits directly before it
        and the value is not shaped like an Indian mobile number. Higher-scoring phone findings are never touched.
        Input/document scanning only."""
        out = []
        for f in findings:
            value = text[f.start:f.end]
            if (f.category == "PHONE_NUMBER" and _SOFTWARE_BEFORE.search(text[max(0, f.start - 40):f.start])
                    and not _WRITTEN_AS_PHONE.match(value) and not _INDIAN_MOBILE.match(re.sub(r"[\s\-]", "", value))):
                continue
            if (f.category == "PHONE_NUMBER" and f.score <= _LOW_PHONE_SCORE
                    and _REFERENCE_BEFORE.search(text[max(0, f.start - 40):f.start])
                    and not _INDIAN_MOBILE.match(re.sub(r"[\s\-]", "", text[f.start:f.end]))):
                continue
            out.append(f)
        return out

    @staticmethod
    def _drop_aadhaar_inside_iban(findings: list[Finding]) -> list[Finding]:
        """A spaced IBAN ("GB82 WEST 1234 5698 7654 32") contains three 4-digit groups that the grouped Aadhaar rule also matches.
        An IN_AADHAAR span lying ENTIRELY inside an IBAN_CODE finding (Presidio validates the IBAN checksum) is dropped, so the
        IBAN keeps its own category and action. Input/document scanning only: replies keep the stricter merged result."""
        ibans = [(f.start, f.end) for f in findings if f.category == "IBAN_CODE"]
        if not ibans:
            return findings
        return [f for f in findings
                if not (f.category == "IN_AADHAAR" and any(s <= f.start and f.end <= e for s, e in ibans))]

    def _with_actions(self, raw: list[RawFinding]) -> list[Finding]:
        out = []
        for r in raw:
            action = self.policy.action_for(r.category)
            if action != "allow":
                out.append(Finding(category=r.category, start=r.start, end=r.end, score=round(r.score, 2), action=action))
        return out

    def findings(self, text: str) -> list[Finding]:
        """Policy-tagged findings for arbitrary text (used for documents). Raises if the engine fails."""
        return self._findings(text)

    @staticmethod
    def merge_findings(findings: list[Finding]) -> list[Finding]:
        """Collapse overlapping spans into one. The strictest (then highest-scoring) finding names the span."""
        merged: list[Finding] = []
        for f in sorted(findings, key=lambda x: (x.start, -x.end)):
            if merged and f.start < merged[-1].end:
                prev = merged[-1]
                winner = max((prev, f), key=lambda x: (SEVERITY[x.action], x.score))
                merged[-1] = Finding(
                    category=winner.category,
                    start=prev.start,
                    end=max(prev.end, f.end),
                    score=winner.score,
                    action=winner.action,
                )
            else:
                merged.append(f)
        return merged

    # ---- values split across neighbouring texts (PDF pages) -------------------------------------------------------
    # Pages are never merged. For each ADJACENT pair a window "tail of page N + \n + head of page N+1" is scanned, and only
    # findings that really straddle the join are kept, each mapped back to a span on both pages. A bare "\n" is the join, so
    # rules that need a label on the same line (password, Aadhaar/PAN/bank labels) do not match across a page break.
    BOUNDARY_WINDOW = 200

    @classmethod
    def _tail(cls, text: str) -> tuple[str, int]:
        """Last BOUNDARY_WINDOW characters, starting at a token boundary, and their offset in `text`."""
        if len(text) <= cls.BOUNDARY_WINDOW:
            return text, 0
        cut = len(text) - cls.BOUNDARY_WINDOW
        if not text[cut - 1].isspace() and not text[cut].isspace():  # cut through a token: drop the partial token
            skip = next((i for i, c in enumerate(text[cut:]) if c.isspace()), None)
            if skip is None:
                return "", len(text)
            cut += skip
        return text[cut:], cut

    @classmethod
    def _head(cls, text: str) -> str:
        if len(text) <= cls.BOUNDARY_WINDOW:
            return text
        end = cls.BOUNDARY_WINDOW
        if not text[end - 1].isspace() and not text[end].isspace():
            end = next((i for i in range(end - 1, -1, -1) if text[i].isspace()), 0)
        return text[:end]

    def boundary_hits(self, texts: list[str], adjacent: list[bool]) -> list[tuple[int, Finding, Finding]]:
        """Findings that straddle the join of texts[i] and texts[i+1] (only where adjacent[i]). Each hit is
        (i, span on texts[i], span on texts[i+1]); offsets are local to each text. Raises if the engine fails."""
        hits: list[tuple[int, Finding, Finding]] = []
        for i, is_adjacent in enumerate(adjacent):
            if not is_adjacent:
                continue
            left, right = texts[i], texts[i + 1]
            tail, offset = self._tail(left)
            head = self._head(right)
            if not tail or not head:
                continue
            join = len(tail)
            for f in self._findings(f"{tail}\n{head}"):
                if f.start < join and f.end > join + 1:  # at least one character on each side of the join
                    hits.append((
                        i,
                        Finding(category=f.category, start=offset + f.start, end=len(left), score=f.score, action=f.action),
                        Finding(category=f.category, start=0, end=f.end - join - 1, score=f.score, action=f.action),
                    ))
        return hits

    def redact_sequence(self, texts: list[str], adjacent: list[bool]) -> tuple[list[str], bool]:
        """Redacts each text (single-text findings plus both halves of every boundary hit) and re-verifies the exact output,
        boundaries included. Returns (redacted texts, clean)."""
        per_text = [self._findings(t) for t in texts]
        for i, left, right in self.boundary_hits(texts, adjacent):
            per_text[i].append(left)
            per_text[i + 1].append(right)
        out = [self.apply_redaction(t, self.merge_findings(f)) for t, f in zip(texts, per_text)]
        clean = all(not self._findings(t) for t in out) and not self.boundary_hits(out, adjacent)
        return out, clean

    @staticmethod
    def _response(findings: list[Finding]) -> PrivacyScanResponse:
        decision = PolicyEngine.strictest([f.action for f in findings])
        return PrivacyScanResponse(
            decision=decision,
            can_proceed=decision in ("allow", "warn"),
            requires_confirmation=decision == "warn",
            findings=findings,
            categories=dict(Counter(f.category for f in findings)),
        )

    @staticmethod
    def apply_redaction(text: str, findings: list[Finding]) -> str:
        for f in sorted(findings, key=lambda x: x.start, reverse=True):
            text = f"{text[: f.start]}[{f.category}]{text[f.end :]}"
        return text

    def _check_length(self, text: str) -> None:
        if len(text) > self._settings.max_message_chars:
            raise AppError(422, "message_too_long", f"Messages are limited to {self._settings.max_message_chars} characters.")

    def _guarded(self, fn, *args):
        """Fail closed: if scanning breaks, nothing is sent anywhere."""
        try:
            return fn(*args)
        except AppError:
            raise
        except Exception as exc:
            logger.error("privacy engine failure: %s", type(exc).__name__)
            raise AppError(503, "privacy_engine_unavailable", "The privacy check failed, so the request was not processed.") from None

    # ---- public async API --------------------------------------------------------------

    async def scan(self, text: str, request_id: str | None = None) -> PrivacyScanResponse:
        self._check_length(text)
        findings = await asyncio.to_thread(self._guarded, self._findings, text)
        result = self._response(findings)
        logger.info("privacy scan request_id=%s decision=%s categories=%s", request_id, result.decision, result.categories)
        return result

    async def redact(self, text: str, request_id: str | None = None) -> PrivacyRedactResponse:
        self._check_length(text)

        def work() -> tuple[str, list[Finding]]:
            redacted = self.apply_redaction(text, self._findings(text))
            return redacted, self._findings(redacted)  # always re-scan the final text

        redacted, findings = await asyncio.to_thread(self._guarded, work)
        result = self._response(findings)
        logger.info("privacy redact request_id=%s remaining_decision=%s", request_id, result.decision)
        return PrivacyRedactResponse(redacted_text=redacted, scan=result)

    async def enforce(self, messages: list[ChatMessage], acknowledged: bool, request_id: str) -> PrivacySummary:
        """Gate for /api/chat: scans every user message. Raises AppError unless sending is permitted."""

        def work() -> list[tuple[int, Finding]]:
            return [(i, f) for i, m in enumerate(messages) if m.role == "user" for f in self._findings(m.content)]

        located = await asyncio.to_thread(self._guarded, work)
        findings = [f for _, f in located]
        decision = PolicyEngine.strictest([f.action for f in findings])
        categories = dict(Counter(f.category for f in findings))
        logger.info("privacy enforce request_id=%s decision=%s categories=%s", request_id, decision, categories)

        details = {
            "decision": decision,
            "categories": categories,
            "findings": [
                {"message_index": i, "category": f.category, "start": f.start, "end": f.end, "action": f.action}
                for i, f in located
            ],
        }
        if decision == "block":
            raise AppError(403, "privacy_blocked", "This message contains sensitive information that policy does not allow to be sent. Redact or edit it first.", details)
        if decision == "redact":
            raise AppError(403, "privacy_redaction_required", "This message contains information that must be redacted before sending.", details)
        if decision == "warn" and not acknowledged:
            raise AppError(409, "privacy_confirmation_required", "This message may contain personal information. Confirm to send it.", details)
        return PrivacySummary(decision=decision, categories=categories)
