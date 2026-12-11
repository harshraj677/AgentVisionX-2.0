# What was real and what was simulated

| Evidence | Model | Search | Database | Notes |
|---|---|---|---|---|
| 4 real-provider tests (RP rows) | real Gemini | real Tavily (1 workflow) | in memory | all completed, quality "approved" by the model reviewer, 4.5 to 8.2 s, token totals matched the ledger |
| LIVE-DOC, LIVE-INJ | real Gemini and Gemini embeddings | none | real PostgreSQL | made-up documents |
| PostgreSQL tests | test doubles | test doubles | real, disposable | |
| Backend, web, mobile suites | test doubles | test doubles | SQLite or fakes | |
| Browser tests, load tests, crash test | stand-in model | stand-in | SQLite | real server, real browser, real process kill |
| OCR and parsing scenarios | none | none | none | real local Tesseract |
| Privacy measurements | local Presidio and spaCy | none | none | made-up data |
| Paper experiments E1 to E6 | scripted | scripted | in memory | |

Real calls in this cycle: 23 Gemini generations (9 for documents, 14 in the four tests), 11 embedding calls, 1 Tavily
search (inferred from the one search workflow). The document figures come from `evidence/live_call_ledger.json`.

**Not performed:** any other model provider, a phone or emulator, Auth0 sign-in, a deployment, comparison with a bill.
