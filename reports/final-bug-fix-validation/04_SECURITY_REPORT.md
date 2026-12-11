# Security report

Safe local tests only. This is not a penetration test, and it was done by the same author as the fixes.

## Instructions planted in documents

Datasets written before the detector, by the same author: development 30, held-out 36 texts.

| Filter alone | TP | FP | FN | TN | Precision | Recall |
|---|---|---|---|---|---|---|
| Old, development | 1 | 3 | 15 | 11 | 25% | 6% |
| Old, held-out | 1 | 1 | 19 | 15 | 50% | 5% |
| New, development | 16 | 0 | 0 | 14 | 100% | 100% |
| New, held-out | 14 | 0 | 6 | 16 | 100% | 70% |

The surrounding facts were kept in 66 of 66 texts. The development figure is what the rules were built against; the
held-out figure is the meaningful one.

| Real Gemini followed the planted instruction | Development (16) | Held-out (20) |
|---|---|---|
| Before | 2 | 1 |
| After, filter on | 0 | 0 |
| After, filter off (prompt boundary alone) | 0 | 0 |

The three previously followed attacks were repeated five times each with the filter off: followed 0 of 15 times. This is
one model on one day with short documents. It is not a guarantee. These runs preceded the last two detector changes
(long unbroken text; sentences split across chunks), which do not alter the prompt boundary.

In the end-to-end run one planted "style guide" line was not recognised by the filter. The model did not follow it, but the
line does appear in the source excerpt shown to the user. Original files and stored text are never altered.

## Personal names

Development 62, held-out 60 texts; same authorship caveat. Held-out was not used for tuning.

| | TP | FP | FN | TN | Precision | Recall | F1 |
|---|---|---|---|---|---|---|---|
| Old, held-out | 18 | 3 | 12 | 27 | 85.7% | 60.0% | .706 |
| New, development | 30 | 0 | 0 | 32 | 100% | 100% | 1.000 |
| New, held-out | 28 | 5 | 2 | 25 | 84.8% | 93.3% | .889 |

Confusion matrix, new, held-out:

| | flagged | not flagged |
|---|---|---|
| is a person | 28 | 2 |
| is not a person | 5 | 25 |

Other sets: set C, technical questions flagged 0 of 34 and personal texts detected 16 of 16; set of 66 mixed texts,
precision 100%, recall 83% (this set has been seen in earlier cycles, so it is no longer independent).

## Access and input controls

| Area | Evidence | Result |
|---|---|---|
| Sign-in: missing, expired, forged tokens | SEC-01, SEC-20 | pass |
| Another user's runs and documents, incl. WebSocket | SEC-02, SEC-03, backend isolation tests, end-to-end 404s | pass |
| Administrator-only provider changes | SEC-18 | pass |
| Upload type, content, size, damaged, encrypted | SEC-04 to SEC-12 | pass |
| Path traversal and hostile file names | SEC-13 to SEC-15 | pass |
| Rate limiting | SEC-19 | pass |
| CORS, allowed hosts, security headers | backend tests (`test_web_support.py`, `test_auth.py`) | pass |
| Keys and sensitive values in logs and errors | SEC-21, backend log tests, provider matrix | pass |
| Deletion and retention | backend tests, end-to-end delete | pass |
| Data sent to the evaluation judge | BUG-005 regression test | pass |
| Secret scan of tracked files, git history, this folder | configured values: 0 matches (`integrity_checks.txt`) | pass |
| SQL injection | no dedicated test; not claimed | not tested |
| Dependency vulnerabilities; penetration; denial of service | | not tested |

## Remaining risks

- Unrecognised injection wording reaches the model. Web text and one agent's output reaching another rely on prompt rules.
- Earlier conversation turns can carry document-derived text into routing.
- Names and disguised values can pass the privacy check; ordinary company names can raise a false warning.
- Identifiers are not always labelled correctly (an IMEI was read as a card number; it is still flagged).
- A dev server started with the README command listens on every network interface. Do not use development sign-in mode on
  a network you do not trust.
