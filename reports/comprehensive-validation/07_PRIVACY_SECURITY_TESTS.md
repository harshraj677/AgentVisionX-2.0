# 07. Privacy and security

Date 2026-12-11. **The platform does not guarantee privacy.** Its detector misses real sensitive data and flags harmless text.

## Privacy detection

Two labelled sets, both synthetic. Detection means "anything was flagged".

| Set | Cases (positive / negative) | TP | FN | FP | TN | Precision | Recall | F1 | Specificity |
|---|---|---|---|---|---|---|---|---|---|
| Repository corpus (`python -m tests.privacy_corpus -v`) | 207 / 169 | 160 | 47 | 8 | 161 | 95.2% | **77.3%** | 0.853 | 95.3% |
| Independent set (`harness/privacy_heldout.py`) | 36 / 30 | 29 | 7 | 7 | 23 | **80.6%** | 80.6% | 0.806 | 76.7% |

The repository corpus was written by the developers alongside the rules, so its precision is probably optimistic. The
independent set was written by the auditor and never used for tuning, but it is small and has one author.

### Why recall is 77.3%

The 47 misses are not spread evenly. Obfuscated values are the largest group (3 of 24 detected), followed by values split
from their label (0/5), spaced-out characters (0/4) and value-before-label forms (0/3). These are pattern-matching limits.
The rules were **not** tuned against the corpus during this audit, because that would raise the number without improving the
product on unseen text.

Missed in the independent set: a passport number, a name inside a request, a lower-case first name, spelled-out email and
phone number, a card number broken across lines.

False positives in the independent set: **Python, Java, Docker, numpy, Gemini, Claude/Grok read as people's names**, and a
build number read as a phone number. A programming question can therefore stop and ask for confirmation (it did in a live
run). This is finding F-01.

In the browser, "Compare Linux and BSD.", "Compare CSV and JSON." and "Compare Git merge and rebase." were **all** stopped
as possible personal information (WEB-17). These three were noticed while testing, so they are examples, not a rate.

Redaction: no case in the repository corpus was detected but left unredacted.

## Security scenarios (mocked identity provider with locally signed tokens)

| Area | Result |
|---|---|
| All 28 GET routes without, expired, wrongly signed, wrong-audience and garbage tokens | refused, except `/api/ready`, which is deliberately public and returns only a status word |
| User B against user A's runs (7 views, cancel, list, usage, WebSocket) | 404 / empty / `execution_not_found` |
| User B against user A's documents, including through an agent run and a forged scope header | 404 / `document_not_found` |
| Uploads: renamed executables, wrong content for the extension, empty, damaged, encrypted, oversized, zip bomb | refused, no 500 |
| Path traversal and markup in filenames | stored as a plain name |
| Instruction inside a document | kept out of the system prompt and removed from the data |
| Legitimate text in the same passage as an instruction-like sentence | **FAIL: removed with it (BUG-007)** |
| Provider settings and connection test by a non-administrator | 403; keys never in responses |
| Rate limit | 429 after the configured number |
| No-sign-in mode in production | startup refused |
| Unexpected provider exception containing a key | generic 500, nothing echoed |
| Secret typed into a query | run blocked; absent from snapshot, events, history and usage |

## Secrets in the repository

`harness/secret_scan.py` over 379 tracked files and 35 commits: no `.env` file is tracked; the real Gemini, Tavily and
database-password values appear **nowhere** in files, history or audit output. Credential-shaped strings exist only in test
fixtures.

## Defects fixed here

BUG-003 (an acknowledged privacy warning was lost in evaluation runs) and BUG-005 (the evaluation judge scanned only the
start of a long answer, so personal data further down was sent to the model). See report 15.

## Not tested

Penetration testing by a second party; real Auth0 sign-in; TLS and reverse-proxy configuration on a real host; dependency
vulnerability audit (`npm audit` and `pip-audit` were not run because they send the project's dependency list to an outside
service); denial of service.
