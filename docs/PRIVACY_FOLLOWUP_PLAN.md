# Privacy Scanner: Follow-up Plan (Phase 8.17.2)

Baseline: [README "Known limitations"](../README.md), `backend/tests/test_privacy_pipeline.py` and, since Phase 3.7, the labelled synthetic corpus (`backend/tests/privacy_corpus.py`, run by `backend/tests/test_privacy_corpus.py`). The original gaps used to be strict `xfail` tests; none remain in `test_privacy_pipeline.py`. Every mistake that is still known is listed with a reason in `KNOWN` in `test_privacy_corpus.py` and asserted to still be wrong, so closing one forces that entry (and the README) to be updated.

**Status (documentation as of Phase 3.11; the table further below shows the original proposal with the outcome added):**
- Phase 8.17.2 widened the grouped 4-4-4 12-digit rule to any first digit. Phase 8.17.3 implemented IFSC (context required), UPI (starter allow-list) and Stage 1 of the assistant-role check (`403 history_privacy_blocked`).
- Phases 3.2-3.6 then implemented, as **context-gated pattern rules**: passwords in prose (3.2), 12 ungrouped digits after an Aadhaar/UID label (3.3), any-case PAN after a PAN label (3.4), `IN_BANK_ACCOUNT` = account label + 9-18 digits, policy block / reply redact (3.5B), and scanning of the break between adjacent PDF pages (3.6).
- Phase 3.7 built the corpus and added Hindi/Hinglish **label words** to four rules (password, labelled Aadhaar, bank account, PAN).
- Phase 3.10 reviewed the false positives (read-only) and Phase 3.11 implemented the four approved narrowing fixes described below.
- Still open: Stage 2 signed replies, obfuscation, value-before-label, label/value on different lines or pages, grouped bank digits, lowercase IFSC, Indian passport / driving-licence / voter-ID / GSTIN, and broader non-English coverage.
- None of this is identifier validation: the custom Aadhaar, PAN, bank-account, IFSC and UPI rules verify no checksum and do not prove that a value is real. Only two built-in Presidio recognizers validate: payment cards (Luhn) and IBANs (mod-97 check digits).

## Phase 3.11 fixes (input and document scanning)

Each fix has failing-first regression tests in `backend/tests/test_privacy_pipeline.py` (sections A3b, A3c, A3d and the Aadhaar year tests).

1. **Password stop-words and masks.** A password value that is exactly `required, optional, mandatory, incorrect, invalid, expired, missing, empty, hidden, unknown` or `click` (optionally in `<>`, followed by `. , ; : ! ?`), or only `* • x # . - _`, is not a secret. Still blocked: `password: letmein`, `password=changeme`, `password = hunter`, `password is Sunshine!`, `password: required123`. Trade-off: a real password equal to one of these words, or made only of masking characters, is missed.
2. **Year triples.** The grouped Aadhaar rule ignores three groups that are all years 1900-2099 (`FY 2021-2022-2023`). Trade-off: a real number whose three groups all look like years now passes, even after an Aadhaar label; one or two year-like groups (`2021 5678 9012`) are still blocked.
3. **IBAN containment.** An `IN_AADHAAR` finding lying entirely inside a checksum-validated `IBAN_CODE` finding is dropped before merging, so a spaced IBAN is `IBAN_CODE` / redact instead of Aadhaar / block. A separate Aadhaar-like number next to it is still blocked, and an IBAN that fails its checksum gives no containment. Applied to user input and documents only: response privacy is unchanged (it still redacts such an IBAN in a reply, where IBAN alone would only warn), and neither Presidio's IBAN recognizer nor the shared `merge_findings` was changed.
4. **Reference-context phones.** A phone finding at the minimum score (0.4) is ignored only when `ref, reference, invoice, order, tracking, txn, transaction, ticket, case` or `isbn` (optionally + `no/number/num/id/#`) sits directly before it and the value is not shaped like an Indian mobile ((+)91 + 6-9 + 9 digits). Higher-scoring matches (`invoice 9876543210` at 0.6, `reference 415-555-2671` at 0.65) and `ref no 919876543210` are still redacted; no global threshold changed. `12345 67890` without a reference word is still a false positive.

Also in Phase 3.11: a log-hygiene test that looked for bare 4-digit substrings (`2345`, `4111`) failed once because a random 12-hex-character request ID can contain them; the collision was reproduced with a forced request ID, and the test now checks full values and fragments that keep a space or letters (`2345 6789`, `4111 1111`, `Hunter2xyz`, ...). Application logging and request IDs were not changed.

## Corpus results (synthetic, author-written; Phase 3.7, extended in 3.11)

376 cases: 207 sensitive, 169 benign (19 cross-page). **160 of 207 sensitive detected (47 missed); 8 of 169 benign wrongly flagged; 0 redaction failures among the detected.** The corpus test reports 383 passing tests = 376 per-case tests + 7 aggregate tests; 55 `KNOWN` entries = 47 misses + 8 false positives. Re-run: `cd backend; .\.venv\Scripts\python.exe -m tests.privacy_corpus -v`. Full backend suite on the same code, offline: 1274 passed, 31 skipped (real-database tests, not run), 0 failed.

How the totals moved (accounting for added cases): the first Phase 3.7 run had 369 cases (158 of 206 detected, 11 of 163 flagged). Phase 3.11 added one sensitive case (a mistyped card number that fails Luhn and is still blocked by the grouped rule) and six benign shop-ledger `khata` cases. On the 370 cases that existed before the khata additions, Phase 3.11 moved detection from 158 (plus the new card case: 159) to 160 (the spaced IBAN) and false positives from 11 to 4. The 4 further false positives are the new `khata` cases.

| Category | Sensitive | Detected | Missed | Benign | Wrongly flagged | Action when detected |
|---|---|---|---|---|---|---|
| PASSWORD_OR_SECRET | 28 | 18 | 10 | 22 | 0 | block |
| IN_AADHAAR | 38 | 29 | 9 | 30 | 2 | block |
| IN_PAN | 21 | 15 | 6 | 21 | 1 | redact |
| IN_BANK_ACCOUNT | 29 | 23 | 6 | 31 | 4 | block |
| US_BANK_NUMBER | 2 | 2 | 0 | 0 | 0 | block |
| IFSC_CODE | 13 | 9 | 4 | 7 | 0 | redact |
| UPI_ID | 13 | 10 | 3 | 7 | 0 | redact |
| PHONE_NUMBER | 19 | 18 | 1 | 11 | 1 | redact |
| EMAIL_ADDRESS | 13 | 9 | 4 | 7 | 0 | redact |
| API_KEY | 12 | 11 | 1 | 7 | 0 | block |
| PRIVATE_KEY | 3 | 3 | 0 | 2 | 0 | block |
| CREDIT_CARD | 11 | 8 | 3 | 5 | 0 | block |
| US_SSN | 3 | 3 | 0 | 2 | 0 | block |
| IBAN_CODE | 2 | 2 | 0 | 1 | 0 | redact |

Plain benign prose (16 cases) produced no findings. Hindi: 14 of 16 sensitive cases detected, Hinglish 17 of 18, and 0 false positives on 14 benign Hindi label-only sentences.

**How to read these numbers.** They measure a small corpus written by the same people who wrote the rules, with many deliberately adversarial cases, so they are neither real-world recall nor precision. Cases and tests are different counts (see above). The provider and embedder used in the tests are recording fakes and the document store is in memory, so nothing here shows real Gemini, a real database, or phone behaviour.

**Known false positives (8):** `order id 2345 6789 0123` and `serial 1234 5678 9012 3456` as Aadhaar (block; kept because the grouped rule also guards mistyped card numbers); `sku ABCDE1234F` as PAN (redact); `12345 67890` as a phone number (redact); four shop-ledger `khata` sentences (`shop khata 123456789 jama`, `kirana khata 1234567890 udhaar`, `khata 2345678901 me likh do`, `दुकान का खाता 123456789 है`) as bank accounts (block). The `khata` cases are a deliberate trade-off: an account-book number after `khata` cannot be told apart from a bank account, and the bank-account rule was not loosened.

**Known misses (47), by cause:** value before label; label and value on different lines; label and value on different PDF pages; obfuscation and spacing (spaced letters or digits, `.` `/` separators, double spaces, zero-width characters, `[at]`, digits as words); grouped bank-account digits; all-letter passwords, `pwd X`, the Hinglish order `password X hai`; lowercase IFSC; Hindi-labelled IFSC; unlisted UPI handles; some card forms (dots, spaced digits, line break).

Deferred after the Phase 3.10 review (not approved, not implemented): single-newline label/value tolerance and cross-page label/value matching (needs a benign table-header corpus first), a PAN structural rule, grouped bank digits, `pwd X`, lowercase IFSC with a label, and obfuscation handling.

Method for every item: (1) write the failing test first with synthetic data, (2) add the rule, (3) run the full suite plus a benign-corpus check for false positives, (4) update the README table. Do not change several recognizers in one patch.

## Priority and approach

| # | Gap | Why it matters | Proposed change | Main false-positive risk | Effort |
|---|---|---|---|---|---|
| 1 | ~~Assistant-role messages are not scanned~~ **Stage 1 DONE (8.17.3)**; Stage 2 (signed replies) open (see analysis below) | A caller can forward sensitive text to the provider inside a message labelled `assistant` | Stage 1: scan assistant-role history with the **response policy** and reject redact/block-level findings | Low if done with the response policy (genuine replies already passed it) | Small |
| 2 | ~~**Passwords in prose** ("my password is X")~~ **DONE (3.2): value needs 6+ characters with a digit or symbol; all-letter passwords and `pwd X` are missed** | Plain-language secrets are the most likely real-world leak | Add a second `PASSWORD_OR_SECRET` pattern: `(password|passwd|pwd|passcode)\s+(is|was|=|:)\s+<value>`; require the value to contain a digit or symbol and not be a stop word | "password is required", "password is incorrect": needs a stop-word list and a minimum-entropy rule | Small-medium |
| 3 | ~~IFSC codes~~ **DONE (8.17.3), context-gated; lowercase not matched** | Bank identifier, easy to match precisely | `\b[A-Z]{4}0[A-Z0-9]{6}\b`, case-sensitive; policy `redact` | Low (fixed shape with `0` in position 5) | Small |
| 4 | ~~UPI IDs~~ **DONE (8.17.3), starter allow-list; list upkeep needed** | Payment identifier; the email rule needs a dot in the domain so it misses these | Pattern `handle@<known PSP suffix>` using a maintained allow-list of handles; policy `redact` | Low with an allow-list; high without one (would collide with emails and @mentions) | Small + list upkeep |
| 5 | ~~**Ungrouped 12-digit Aadhaar**~~ **DONE (3.3), label required (Aadhaar/UID); no checksum; bare 12-digit numbers are deliberately not flagged** | Common when pasted from a form | Only with a context word nearby (aadhaar, aadhar, uid) OR a valid Verhoeff checksum with first digit 2-9; otherwise leave | Order numbers, timestamps, `91`+mobile numbers: context/checksum requirement is essential | Medium |
| 6 | ~~**Lowercase PAN**~~ **DONE (3.4), PAN label required; uppercase shape alone is still flagged (SKU-shaped codes are a known false positive)** | Users type lowercase | Case-insensitive match **only** with a context word ("pan", "permanent account") nearby | 10-character alphanumeric codes everywhere: context requirement is essential | Small |
| 7 | ~~**Bank-account heuristic**~~ **DONE (3.5B): new category `IN_BANK_ACCOUNT` (label + 9-18 digits; input block, reply redact); US rule kept; value-before-label and grouped digits missed** | Today only `US_BANK_NUMBER` with context fires (and some 14-digit runs match as cards by Luhn coincidence) | Custom recognizer: context words (a/c, acct, account no) + 9-18 digits; policy block/redact; keep US rule | Phone numbers, reference numbers: measure before enabling | Medium |
| 8 | ~~**Values split across PDF pages**~~ **DONE (3.6) for values that straddle adjacent pages; a label on one page and its value on the next is NOT matched (conservative join)** | Each page is scanned alone | Also scan the concatenation of adjacent pages (or a window of the last/first ~200 characters of neighbours) and map findings back; keep per-page offsets for redaction | None new (same recognizers); extra CPU | Medium |
| 9 | **False-positive review** (corpus built in 3.7, see results above; review and fixes not started) | Review friction pushes users to "index as-is" or abandon | Build a labelled benign + sensitive corpus (synthetic, versioned in the repo), measure precision/recall per category, then tune thresholds/context rules | n/a | Medium, ongoing |
| 10 | **Only partly tested (Phase 3.7 added a first, small set of Hindi, Hinglish and obfuscation cases)** | Unknown quality | Non-English text (Hindi, Hinglish), obfuscation (spaced letters, words for digits), identifiers split across chat messages, Indian passport / driving-licence / voter-ID / GSTIN, very long inputs | n/a | Research |

Known false positives today (documented by tests, not caused by the Aadhaar change): capitalised words tagged `PERSON`; a 5+5 digit pair such as `12345 67890` tagged as a phone number; an SSN-shaped number tagged as a phone number; some 14-digit runs tagged as payment cards; a 16-digit grouped number that is not a card is flagged because its last three groups look like a 12-digit identifier (accepted trade-off of the broader Aadhaar rule). The Phase 3.7 corpus added SKU-shaped uppercase PAN codes and the 5+5 digit phone pair as still-open false positives; the year-triple, password-prose and reference/invoice phone false positives it found were fixed in Phase 3.11, and the shop-ledger `khata` cases are a documented trade-off (current list in the corpus results above). Keep these visible in the README rather than silently tuning them away.

## Assistant-role messages: trust model and recommendation

**Facts (from the code).**
- `POST /api/chat` accepts `messages` with roles `user` and `assistant` (`schemas/chat.py`). The input gate scans only `role == "user"` messages (`PrivacyService.enforce`). Everything else is forwarded to the provider.
- The mobile app sends its own stored conversation, including the assistant replies it received earlier. Those replies came back through the **response privacy** gate, which redacts or blocks API keys, private keys, passwords, cards, SSN/Aadhaar/passport numbers and bank numbers before returning them, and re-verifies that no redact/block-level finding survives.
- There is no authentication yet, so any caller can send any `assistant` text. Client-supplied assistant messages are **not trusted**.

**Options.**
| Option | Idea | Compatibility | Verdict |
|---|---|---|---|
| A | Scan assistant messages with the **input** policy, same as user messages | Breaks legitimate chats: a genuine reply may contain an email or phone number (the response policy only *warns* for those), and the next turn would be rejected as "redact required" | Rejected |
| B | Scan assistant messages with the **response policy** and reject if any redact/block-level finding is present | Genuine replies pass by construction (that is exactly what the response gate guaranteed). Only forged or very old messages fail. Unchanged for clean histories | **Recommended Stage 1** |
| C | Sign each assistant reply (HMAC with a server secret) and require the signature to be echoed back; scan unsigned assistant messages | Strongest without server state; needs a new server secret, a response-field and a mobile change; existing stored conversations have no signatures | Stage 2 |
| D | Keep conversation state on the server and accept only the new user message | Cleanest trust model; large architecture and data-retention change | Later, with accounts |

**Residual risk of B.** The response policy only warns for emails, phone numbers, PAN, IBAN, so a forged assistant message could still carry those past the gate. Option C closes that. Document it until Stage 2.

**Compatibility analysis for B.**
- Clean conversations: no change.
- A conversation created while `RESPONSE_PRIVACY_MODE=allow` or `warn` that contains secrets in a stored reply, or one created before the policy was tightened: the next request fails with a specific error (proposed `403 history_privacy_blocked`, with the offending message index and categories, never the value). The app must then offer "start a new conversation" or "remove that message". This must be a distinct error code so the UI does not show a generic failure.
- Cost: one extra scan per assistant message (results are already cached by text hash in the detector).
- Failure mode: if the scan engine is unavailable, fail closed (same `503 privacy_engine_unavailable` as today).

**Tests to write first (none exist yet except the current-behaviour pair in `test_privacy_pipeline.py`).** Forged assistant message with each redact/block-level category is rejected and never reaches the provider; a genuine reply produced by the response gate round-trips (post a reply with a redacted placeholder and an email, expect 200); policy-mode matrix (`policy`, `allow`, `warn`, `redact`, `block`); scanner failure fails closed; logs and the error body contain no value; the strict-xfail `test_gap_assistant_role_messages_should_be_scanned` is converted to a normal test.

**Implemented (Phase 8.17.3):** Option B as Stage 1, with the error code `history_privacy_blocked` (`ResponsePrivacyService.check_history`, called from `ChatService.chat` before routing). Tests: `tests/test_history_privacy.py`. **Still open:** Stage 2 (signed replies), which depends on the authentication work and was deliberately not started.
