# Defects

## Fixed in this cycle

| ID | Was | Now | Proof |
|---|---|---|---|
| BUG-007 | One instruction-like sentence removed the whole passage | Only that sentence, and directly following sentences addressed to the AI, are replaced by a marker. Page and source references are kept. A security log line (no document text), an audit record, a run warning and a web warning are added | SEC-17, WEB-19, LIVE-DOC-01 to 06, backend tests |
| F-01 | Technology names warned as personal names | A fixed list suppresses person findings for them. Names that are also people's names are suppressed only beside other technical words. Other privacy detectors are untouched | WEB-17, PRIV-T-01 to 34, backend tests |
| F-02 | No site icon | Added | WEB-01 |
| F-03 | A message needing redaction could not be sent from web chat | Redact, preview, then send or cancel | WEB-18 |
| F-04 | Budget read "ok" although some calls had no price | Reads "unknown" and shows the priced part | COST-09, web test |
| F-05 | A run cut off by a crash stayed "running" | Closed as failed (`server_interrupted`) at the next start | WEB-20, server restart test |

BUG-001 to 006, 008 and 009, fixed during the audit, are still uncommitted and still pass their tests.

## Unresolved

| ID | Severity | Problem |
|---|---|---|
| RISK-INJ (LIVE-INJ-03) | High | Instructions in wording the filter does not know reach the model, which may follow them |
| F-01-MISS (PRIV-P-01, 07, 14, 15) | Medium | Some personal names are not detected by the small language model |
| Privacy recall | Medium | 47 of 207 sensitive texts in the developer corpus still pass, mostly deliberate obfuscation |
| Phone false positive | Low | A build number in the 66-text set is read as a phone number |
| Multi-document answer | Low | A real two-file comparison gave both figures but began "Insufficient evidence" (LIVE-DOC-05 checks the figure only). The baseline's control without injection did the same |
