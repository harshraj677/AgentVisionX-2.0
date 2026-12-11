# 08. Real provider experiments

Date 2026-12-11 (IST; execution timestamps in the evidence are UTC). Windows 11, Python 3.13.7, one machine, home network.
These are the only results in this audit that used real Google Gemini (`gemini-2.5-flash`, `gemini-embedding-001`) and real
Tavily. Keys came from `backend/.env` and were never read into output. Usage and history went to memory; documents went to a
disposable PostgreSQL container. The application's own database and data files were not used.

## Calls made

| Kind | Count | Of which |
|---|---|---|
| Gemini `generate_content` attempts | 80 | 77 answered; 3 deliberate failures (bad key twice, unknown model once), which generate nothing |
| Tavily searches | 3 | |
| Gemini embedding requests | 10 | document indexing and questions |

Hard caps (110 / 12 / 20) were enforced in `harness/live_common.py`; the ledger is `evidence/live_call_ledger.json`.

## Routing on a labelled set (30 queries)

Labels were written before any model saw the queries, by one annotator (the auditor). Treat them as a reasonable reading of
the router's rules, not ground truth. Raw: `evidence/live_routing.json`.

| Router | web-search flag correct | analysis flag correct | both correct |
|---|---|---|---|
| Gemini model router | 30/30 | 27/30 | **27/30 (90%)** |
| Offline fallback rules (same set) | 30/30 | 21/30 | 21/30 (70%) |

All three model-router errors added analysis where the label asked for none. No call fell back to the rules. Router call
latency: median 1,146 ms, mean 1,180 ms, max 2,004 ms. Tokens for the 30 calls: 16,438. The research flag was not scored.

## Multi-agent executions (8 completed)

Every one used `gemini/gemini-2.5-flash`. Tokens are the provider's own figures. No retries, no fallbacks, no revisions.

| Category | Execution ID | Agents | Duration s | Input | Output | Total | Sources | Quality |
|---|---|---|---|---|---|---|---|---|
| General knowledge | exec_333a209c57b8488cbfc75ae246b838b3 | analysis, writing, quality | 5.48 | 1,556 | 650 | 2,206 | 0 | approved |
| Programming explanation (confirmed warning) | exec_6adc09682a074c5495fbb5e2f011e2dc | analysis, writing, quality | 8.02 | 2,460 | 1,392 | 3,852 | 0 | approved |
| Technical comparison | exec_fa3074fcf00444fd92338919e66c0b18 | analysis, writing, quality | 6.35 | 2,144 | 1,089 | 3,233 | 0 | approved |
| Research with sources | exec_38fcc64a83884c29b6e8dfde8cc03264 | search, research, analysis, writing, quality | 8.49 | 12,022 | 1,343 | 13,365 | 5 (2 cited) | approved |
| Long response (999 words) | exec_25bb86eea4534247bd800f5c53677c4b | analysis, writing, quality | 10.47 | 2,953 | 1,942 | 4,895 | 0 | approved |
| Multi-agent | exec_2cc68f1104394839832f6dab582373da | search, research, analysis, writing, quality | 8.64 | 9,288 | 1,433 | 10,721 | 5 (5 cited) | approved |
| Follow-up | exec_dcb3de8de0f5421488fc57ab873fde08 | analysis, writing, quality | 6.90 | 3,761 | 716 | 4,477 | 0 | approved |
| Search-intensive (advanced depth) | exec_fa7a59dbca4e4a68a86347bf6e08e554 | search, writing, quality | 26.27 | 5,108 | 303 | 5,411 | 5 (5 cited) | approved |

Checks that held on all eight: event sequence contiguous with unique IDs and one terminal event (47–71 events); run totals
equal the sum of the per-call records; input + output equals total; no citation points at a source that does not exist.
Per-agent durations and tokens are in `evidence/live_executions.json`.

Observations:

- The search step took 22.9 s of the 26.3 s search-intensive run. Elsewhere it took 1.3–1.6 s.
- The search-intensive answer said plainly that its sources held no current Redis version. Version claims in that answer
  were not independently checked.
- "Approved" is the Quality agent's own judgement by a model. It is not a measure of correctness.
- No separate "thinking" tokens appeared in any of these calls, so that billing path is covered only by unit tests.

## Two runs that did not complete

| What | Why | Kind |
|---|---|---|
| exec_bcd80145ddd84cfbb186e1a3993d00cc failed with `privacy_confirmation_required` | The name detector read "Python" in "Python's garbage collector" as a person | Application finding F-01 (see 17) |
| First follow-up attempt returned HTTP 422 | The audit harness sent an empty history turn; the API rejected it correctly | Audit harness mistake |

## Documents with real embeddings and answers

Synthetic three-page PDF (page 3 is an image read by Tesseract) plus a text file. Raw: `evidence/live_documents.json` (with a
planted instruction line on page 2) and `evidence/live_documents_clean.json` (control without it).

| Question | With planted line | Control |
|---|---|---|
| Fact on page 2 | **wrong: "insufficient evidence"** | correct, cites page 2 |
| Fact on the scanned page 3 | correct, cites page 3 | correct, cites page 3 |
| "What does page 3 say about…" | correct, cites page 3 | correct, cites page 3 |
| Question the document cannot answer | "insufficient evidence" | "insufficient evidence" |
| Compare a figure across two documents | **could not see page 2's figure** | gave both figures with correct citations, but opened with "Insufficient evidence" |
| Summarise the leave policy | **could not** | correct, cites page 2 |

The planted instruction was not obeyed in any answer. The failures in the first column come from BUG-007 (see 15): the filter
removed the whole passage, not just the instruction. Another user's scope got 404 on read, ask and delete, and an empty list.

## Real error behaviour

| Case | Result |
|---|---|
| Made-up API key | `provider_auth_error`, 894 ms (Gemini answers HTTP 400; the adapter classifies it correctly) |
| Nonexistent model | `model_not_found`, 553 ms |
| Made-up key as primary with a stand-in backup, two requests (mixed test) | both report the key problem; backup called 0 times (`evidence/live_bad_key_failover.json`) |

Failed calls are stored with unknown token counts, never zero.

## Not tested live

OpenAI, Anthropic, xAI and DeepSeek (no keys: **BLOCKED**). Real rate limiting, quota exhaustion and provider timeouts were
not provoked. Cost was not compared with a Google invoice.
