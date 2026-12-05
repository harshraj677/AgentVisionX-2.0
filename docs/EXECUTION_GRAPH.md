# Execution graph (Phase 1)

Phase 2 adds a third workflow, `agents`, to this same graph: see [MULTI_AGENT.md](MULTI_AGENT.md). It also adds the
`queued` and `cancelled` states and a cancel route. The linear rules below still describe Chat and Research.

Chat and Research requests from the app run as **executions**: a graph whose node states are reported by the backend
pipeline as it runs. There are no timers or simulated transitions. `POST /api/chat` and `POST /api/research` still work
as before and share the same service code.

## Workflows

| Chat (5 nodes) | Research (7 nodes) | Real operation |
|---|---|---|
| Query Input | Query Input | request validation |
| Input Privacy Check | Input Privacy Check | local privacy gate (chat also checks earlier assistant replies) |
| Context Analysis | Route Planning | task classification (chat) and model routing |
| - | Retrieval | one Tavily search and source selection |
| Response Generation | Response Generation | provider call, including any fallback |
| Response Safety Check | Response Safety Check | reply privacy scan |
| - | Citation Check | removes citations and links that match no source |

Deliberately **not** nodes: **Reasoning** (not observable; it happens inside the provider call), **Retrieval in Chat**
(chat retrieves nothing), and **Quality Check** (nothing judges answer quality). Each snapshot lists these under
`unavailable_stages` with the reason. Document Q&A (`/api/documents/ask`) is not traced yet.

Definitions: `backend/app/executions/workflows.py`. The services report progress with `with trace.stage("node_id")`.

## Lifecycle

- Execution: `pending -> running -> completed | failed`.
- Node: `pending -> running -> completed | failed`; nodes that never ran become `skipped` when the execution fails.
- `completed` is refused unless every node completed.
- A timeout (`EXECUTION_TIMEOUT_SECONDS`) or server shutdown fails the running node.

## API

| Method and path | Returns |
|---|---|
| `POST /api/executions` | `202` and the snapshot. Body: `{"workflow":"chat","chat":{...ChatRequest}}` or `{"workflow":"research","research":{...ResearchRequest}}` |
| `GET /api/executions/{id}` | Full snapshot: nodes, edges, logs, error, usage, and `result` (the normal chat or research response) |
| `GET /api/executions/{id}/graph` | Node statuses and edges |
| `GET /api/executions/{id}/logs` | Logs |
| `WS /api/executions/{id}/ws` | A snapshot, then events |

A malformed start request returns `422`. A pipeline failure is **not** an HTTP error: it appears as
`status: "failed"` with `error: {code, message, status_code, details}`.

### WebSocket

Server messages: `snapshot`, `event`, `heartbeat` (every 15 s), `pong`, `error`. The only accepted client message is
`{"type":"ping"}`; after 5 invalid messages the server closes the socket. Close codes: `1000` finished, `1013` client
fell behind, `4400` bad messages, `4401` not signed in, `4404` unknown execution, `4429` limited.

Event types: `execution.started|completed|failed`, `node.started|completed|failed|skipped`, `node.log` (`node_id` is
null for execution-level lines). Each event has `event_id`, `seq`, `execution_id`, `event_type`, `timestamp`,
`node_id`, `status`, `data`. `seq` has no gaps, so a client ignores anything at or below its snapshot's `last_seq` and
re-fetches the snapshot if a number is skipped.

The mobile app (`services/executionFollower.ts`) reconnects with backoff, polls the snapshot every 1.5 s while the
socket is unavailable (every 10 s as a safety net otherwise), and stops waiting after 180 s.

## Privacy and access

- `query` is null until the input privacy gate approves the text. A blocked prompt is never stored in the graph.
- Generation nodes hold metadata only. Reply text appears only after the response privacy scan, in its scanned form.
- Errors from unexpected exceptions are replaced with a generic message.
- `AUTH_MODE=oidc`: only the user who started an execution can read or stream it (`Authorization` header, also on the
  WebSocket handshake). The mobile app does not sign in yet, the same as for its other requests.
- `AUTH_MODE=dev_header`: there is no identity, so anyone holding the random 122-bit ID can read that execution.
  Server access logs include request paths, and therefore IDs.

## Limits

Executions are kept **in memory** in one server process: they are lost on restart, expire after
`EXECUTION_TTL_SECONDS` (default 3600), and do not work across multiple workers. At most `EXECUTION_MAX_ACTIVE`
(20) run at once and `EXECUTION_MAX_STORED` (200) are retained. "Stop waiting" in the app does not cancel the work on
the server. Query and reply copies inside nodes are cut at 4000 characters; `result` is complete.

## Tests

- Backend: `tests/test_executions_unit.py`, `tests/test_executions_api.py`, `tests/test_mobile_contract.py`.
- Mobile: `tests/execution.test.mjs` (state, WebSocket handling, recovery; no component rendering tests).
  `tests/fixtures/execution-*.json` are recordings of real backend traffic with a fake AI provider.

## Manual check

1. Start the backend and the app (see the README quick start). **Restart a backend that was already running.**
2. In Chat, send a message. Tap the progress card under the conversation to open the graph. Fast steps finish in
   milliseconds; Response Generation stays "Running" while the model works.
3. Tap a node to see its input, output, timings and logs.
4. Failure: stop the backend's internet access, or set an invalid `GEMINI_API_KEY` and restart. Response Generation
   fails and Response Safety Check is skipped.
5. Privacy: send a message containing something shaped like an API key. The privacy review should stop it before it is
   sent.
6. Recovery: while a request runs, turn the phone's Wi-Fi off and on. Or open the graph from an earlier reply with
   "Execution graph" (works until the server restarts or the execution expires).
7. Research: ask a question (needs `TAVILY_API_KEY`) to see the Retrieval and Citation Check nodes.
