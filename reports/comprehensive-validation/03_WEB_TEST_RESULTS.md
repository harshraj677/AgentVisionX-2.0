# 03. Web test results

Date 2026-12-11. Node 22.19, Next.js 16.5.0, React 19.3.1. Run from `web/`.

## Unit and component tests (jsdom, stubbed API)

| Run | Command | Total | Passed | Failed | Skipped | Duration |
|---|---|---|---|---|---|---|
| Baseline | `npm test` | 99 | 99 | 0 | 0 | 31.1 s |
| Final, first attempt (backend suite running at the same time) | `npm test` | 99 | 97 | 2 timeouts | 0 | stalled |
| Final, three runs on its own | `npm test` | 99 | 99 | 0 | 0 | 10.3–10.5 s |

The two timeouts hit the 5 s limit (`voice.test.tsx`, `web.test.tsx`) and did not recur. Classed as **environment / flaky
under load**, not an application defect. Files: voice 44, web 28, intelligence 7, overview 7, lab 5, replay 5, providers 3.

`npm run typecheck`: clean. `npm run build`: succeeds, 16 routes.

## Browser tests (new in this audit)

`harness/browser_tests.py`: the **built** app (`next start`) in headless Microsoft Edge against a real uvicorn server with a
**stand-in model, search and embeddings**. Output `evidence/browser_tests.txt`, screenshots `evidence/screenshots/`.
**15 passed, 2 failed.**

| ID | Scenario | Result |
|---|---|---|
| WEB-01 | every route loads cleanly | **FAIL**: one 404 for `/favicon.ico` on `/` (F-02) |
| WEB-02 | chat, live graph, answer, tabs, token figure matches the server | pass |
| WEB-03 | reload mid-run, reopen the conversation from History | pass |
| WEB-04 | every WebSocket closed at once: polling still finishes | pass |
| WEB-05 | cancel; server agrees | pass |
| WEB-06 | JSON export equals the server snapshot | pass |
| WEB-07 | replay opens and starts no new run | pass |
| WEB-08 | email address: refused until redacted | pass (see F-03) |
| WEB-09 | API-key-shaped text: blocked | pass |
| WEB-10 | Playground: save, run, new version | pass |
| WEB-11 | evaluation with a flagged question: confirm, then completes | pass |
| WEB-12 | attach a text file in chat and ask | pass |
| WEB-13 | usage totals; cost only after a price is entered | pass |
| WEB-14 | 13 routes at 390, 768 and 1366 px wide: no sideways scrolling | pass |
| WEB-15 | backend unreachable: the page says so | pass |
| WEB-16 | a person's name: warned, runs only after confirming | pass |
| WEB-17 | three ordinary technology questions with no personal data | **FAIL**: all three warned (F-01) |

The script's first runs also failed several cases through the auditor's own mistakes (wrong form selectors, Replay looked up
as a button when it is a link, a stand-in model that could not answer document runs, and expecting a confirmation for an
email address where the policy requires redaction). Those were corrected in the script; no application code changed for
them.

## Observation: F-03

When a message needs redaction, Chat shows the reason and only a "Try again" button, which fails the same way. There is no
redact action on that screen; the user has to retype the message.

## Not tested

Browsers other than Edge; a signed-in (Auth0) session; real microphone and speech; accessibility; visual comparison against
earlier screenshots.
