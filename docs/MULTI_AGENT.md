# Multi-agent orchestration (Phase 2)

A third execution workflow, `agents`, beside `chat` and `research`. It uses the same recorder, store, WebSocket,
authentication and privacy gates. Nothing is simulated: a node changes state only when the work does.

## Flow

```
query_input -> input_privacy -> agent_routing -> [selected agents, as a dependency graph] -> final_response
```

Code: `backend/app/agents/` (`contracts`, `registry`, `router`, `planner`, `scheduler`, `specialists`, `orchestrator`).

## Agents (fixed registry)

| Agent | Real operation | Depends on |
|---|---|---|
| Search | one Tavily search, validated and de-duplicated sources | nothing |
| Research | model call over the sources: findings, conflicts, gaps | Search |
| Analysis | model call: requirements, comparison, recommendation | Research or Search, or nothing |
| Writing | model call: the response | the other selected branches |
| Quality | model call plus citation checks: approve or reject | Writing |

There is no way to register another agent at run time. Model calls go through the existing model router.

## Routing

The router model returns four yes/no answers, an optional search query and a one-line reason under a strict schema
(unknown keys are rejected). Code maps them to agents, so the model cannot name or invent one. Rules: Writing and
Quality always run; Research implies Search. If the model call fails or its output is invalid twice, local keyword rules
are used and the decision is marked `source: "fallback"` (shown in the app). A missing provider fails the execution.

Analysis runs **in parallel** with the web branch when the router says it does not need the retrieved information.

## Failures

- Retry: only transient errors (timeouts, provider/search errors, rate limits, invalid output), at most
  `AGENT_MAX_RETRIES` (1). The existing model fallback may also apply inside one attempt.
- A step whose required input is missing is `skipped`. Independent branches finish.
- If Analysis fails but Research succeeded, Writing continues and the result is marked `degraded`.
- With no draft, the execution **fails** with the first cause. No response is invented.
- Quality rejection starts a new Writing + Quality pass, at most `AGENT_MAX_REVISIONS` (1). The last draft is returned
  with `quality.status`: `approved`, `rejected` or `unverified` (no review of that draft).
- Cancel marks every unfinished node `cancelled` and stops the tasks. A provider may still bill a call already sent.
- There is no resume: a failed run keeps its completed agent outputs for inspection, but you start a new one.

## Privacy and access

- The input privacy gate runs before routing or any agent.
- Every model-written string passes the response privacy policy before it is stored or passed on.
- Web page text goes to later agents marked as untrusted; it is never serialised to the client (only short snippets).
- A query longer than the search limit may be replaced by the router's short search query, if it passes the privacy
  scan; otherwise the query is truncated.
- The shared context lives in memory for one run and holds no keys or tokens. In `AUTH_MODE=oidc` another user's
  execution returns 404 on every route and the WebSocket.

## API

Start: `POST /api/executions` with `{"workflow":"agents","agents":{"query": "...", "privacy_ack": false}}`. Optional:
`routing_policy`, `provider`, `model`, `search_depth`, `max_sources`, `time_range`, `prompt_source`.

| Route (new unless noted) | Returns |
|---|---|
| `GET /api/agents` | the registry |
| `GET /api/executions/{id}` (existing) | snapshot; now has `orchestration`, nodes have `agent_id`, `depends_on`, `attempts` |
| `GET /api/executions/{id}/graph`, `/logs` (existing) | graph nodes now include `agent_id`, `depends_on` |
| `GET /api/executions/{id}/plan` | routing decision and plan |
| `GET /api/executions/{id}/agents`, `/agents/{agent_id}` | per-agent passes (input, output, timing, usage) and logs |
| `GET /api/executions/{id}/events?after=N` | stored events after sequence N |
| `POST /api/executions/{id}/cancel` | cancels (any workflow); idempotent |

`result` of a completed run: `response`, `selected_agents`, `routing`, `quality`, `sources`, `citations`, `degraded`,
`failed_agents`, `usage`, `models`, `privacy`, `response_privacy`.

## Events

Envelope: `event_id`, `execution_id`, `seq` (the sequence number), `timestamp`, `event_type`, `node_id`, `agent_id`,
`status`, `data` (the payload).

`agent.queued|started|completed|failed|skipped|cancelled|retrying|log`, `orchestration.plan_created|started|completed|
failed|cancelled`, `quality.review_started|completed`, plus the existing `execution.*` (now also `cancelled`) and
`node.*` (non-agent steps). `orchestration.plan_created` carries the whole graph and is sent again for a revision.
`execution.completed|failed|cancelled` is always last.

## Usage figures

Token counts are the provider's. If any call in a total did not report usage, that total is unavailable (null), not
estimated. Tavily reports none. No cost is calculated.

## Limits

- Executions are in memory in one process (as in Phase 1) and expire.
- One start request counts once against the rate limit, although a run makes several provider calls
  (typically 3 to 7; more with retries and revisions).
- The Agents screen does not keep a history list.

## Tests

- Backend: `tests/test_agents_units.py`, `tests/test_agents_api.py` (fake model and search, real everything else).
- Mobile: `tests/agents.test.mjs`, with fixtures recorded from the backend. Logic and view models only; no component
  rendering tests.
- Real providers (spends quota): `RUN_REAL_PROVIDER_TESTS=1 python -m pytest -m real_providers -s`.
  Needs `GEMINI_API_KEY`; the web workflow also needs `TAVILY_API_KEY`.

## Manual check on a phone

1. Restart the backend and the app. Home, then Agents.
2. "Write a professional email requesting an internship": Writing and Quality only.
3. "Compare the latest AI models on pricing" (needs Tavily): all five; tap an agent to open its detail screen.
4. Start a run and press Cancel: unfinished agents show Cancelled.
5. Turn Wi-Fi off and on during a run: the graph recovers.
