# 17. Remaining limitations

Date 2026-12-11.

## Open findings (need a decision)

| ID | Finding | Impact | Options |
|---|---|---|---|
| BUG-007 | Chunking joins lines, so the injection filter replaces a whole passage when one sentence looks like an instruction | wrong "insufficient evidence" answers; confirmed with real Gemini | (a) filter sentence by sentence: keeps content, gives an attacker's neighbouring sentences more room; (b) keep as is and show the user that text was removed; (c) keep the passage, mark the sentence as untrusted data and rely on the model |
| F-01 | The name detector reads technology words as people (Python, Java, Docker, JSON, "Compare Git") | ordinary questions stop for confirmation | (a) allow-list of technology terms: narrow, safest; (b) `PRIVACY_POLICY` PERSON = allow: no warnings, real names go unwarned; (c) larger language model: slower, effect unmeasured |
| F-02 | No favicon: 404 on every first load | cosmetic | add an icon file |
| F-03 | Chat offers no redact action when redaction is required | user must retype | add a redact button (a UI change, so not made in an audit) |
| F-04 | A budget can read "ok" while a large call has no price (COST-09) | false reassurance | show "incomplete" when any call is unpriced |
| F-05 | A run cut off by a server crash reads "running" for 660 s | misleading screen after a crash | mark unfinished runs interrupted at startup (safe only with one server process) |

Smaller notes: the price-based figure is labelled "Actual cost"; a failed run shows no total on its page; Gemini quota
exhaustion arrives as HTTP 429 and therefore does fail over; the `README.md` Expo version is out of date.

## Not guaranteed

- **Privacy.** On an independent set, one in five sensitive texts was missed. Do not present the app as privacy-safe.
- **Correctness of answers.** "Approved" is a model's judgement of a model's answer.

## Scale and operation

- One server process. Rate limits, provider health and live events are in memory, so a second process would not share them.
- With history on, throughput with a stand-in model levelled off near 10 runs per second on this laptop.
- History and usage are SQLite files; in deployment they are in the `appdata` volume, which the database backup does not
  cover.

## Blocked or not tested

OpenAI, Claude, xAI and DeepSeek live calls and real provider-to-provider failover; mobile app on a device or emulator and
any APK; real Auth0 sign-in; deployment on a real host and `docker compose up` of the whole stack; invoice reconciliation;
real rate limits, quota and timeouts; load with real providers; soak testing; dependency vulnerability audit; penetration
test; non-English, photographed or handwritten OCR; answer quality against ground truth; real microphone; browsers other
than Edge; accessibility; backup and restore drill.

## Limits of this audit's own evidence

The auditor wrote the routing labels and the second privacy set alone. Performance figures come from one session each on a
shared laptop. OCR samples were clean and computer-rendered. Seven of the paper's twenty references were checked.
