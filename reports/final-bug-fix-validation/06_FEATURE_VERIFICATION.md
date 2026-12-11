# Feature verification

"Yes" means it worked in the tests named, with the stated limit. It does not mean verified in production.

| Feature | Works? | Evidence | Test type | Limitations |
|---|---|---|---|---|
| Chat and live execution graph | yes | WEB-02 | browser | stand-in model |
| Five agents and orchestration | yes, with one issue | AGT-*, `live_end_to_end.json` | scenario, live | router sometimes omits research |
| Cancellation | yes | WEB-05, AGT-22 | browser, scenario | needs a run slow enough to cancel |
| Live logs panel (maximise, filter, follow) | yes | WEB-21 | browser | |
| Live events, order, reconnect, polling fallback | yes | TRC-01 to 04, WEB-03, WEB-04 | scenario, browser | |
| History, replay, export | yes | HIS-01, HIS-02, WEB-06, 07, 22 | browser, scenario | |
| Crash recovery | yes | WEB-20 | real server | one server process per history file |
| Token and cost accounting | yes | COST-*, WEB-13 | scenario, browser | never compared with an invoice |
| Budgets | yes (warnings) | COST-06 to 09 | scenario | do not stop spending |
| Provider failover | yes except Gemini quota | `03_REAL_VS_SIMULATED.md` | simulated, Gemini live | four providers never called for real |
| Provider settings | yes | WEB-23, SEC-18 | browser | no keys shown |
| Documents: PDF, DOCX, TXT, PNG, JPG, WEBP | yes | DOC-10 to 14, SEC-04 to 12 | real parsing | 200-page PDF accepted, 301 refused |
| OCR: scanned, rotated, skewed, mixed | yes | DOC-01 to 08, 11, 15 to 17 | real OCR | English, printed text; no handwriting or complex tables |
| Citations, follow-ups, multi-file answers | yes | `live_end_to_end.json` | live | few short documents; answer quality not scored |
| Document injection protection | partly | `04_SECURITY_REPORT.md` | evaluation, live | see held-out misses |
| Privacy check and redaction | partly | `04_SECURITY_REPORT.md`, WEB-08, 09, 16, 18 | evaluation, browser | misses and false alarms listed |
| Prompt Playground | yes | PLY-01 to 04, WEB-10 | scenario, browser | |
| Evaluations | yes | EVL-01, WEB-11 | scenario, browser | judge quality not validated |
| Usage, analytics, activity, settings screens | yes | API-01, WEB-01, WEB-14 | browser | Edge only; three screen sizes |
| Voice input | not tested for real | web tests | simulated | no microphone test |
| Mobile app | not verified on a device | 101 tests, bundle | unit | BLOCKED |
| Auth0 sign-in | not verified live | token tests | simulated | BLOCKED |
| Container data persistence | yes | OPS-02 | real Docker | |
| Database backup and restore scripts | yes | OPS-05 to 08 | real disposable database | SQLite files have no backup script |
