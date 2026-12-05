# Chat routing and AI usage dashboard

## Chat

The app sends every Chat message as an execution with workflow `agents`: the latest message as `query`, up to 30 earlier
turns as `history`, and `conversation_id`. The router picks from the five fixed agents and labels a task category (a
label only). History goes through the same privacy checks as before. For follow-ups, web search uses the router's
self-contained search query. `POST /api/chat` still exists and is unchanged.

A Chat message now costs at least three model calls (router, writing, quality), more with analysis, research or a
revision.

## Token methodology

- Recorded once per real provider call, inside the model router, so retries, fallbacks, routing and quality revisions
  are all included and nothing is counted twice.
- Only provider-reported numbers are stored. A failed, timed-out, cancelled or unreported call is stored with no figure.
- Dashboard totals add the reported calls and say how many calls reported nothing. A single Chat run total is shown as
  unavailable if any of its calls reported nothing.
- Nothing is estimated. Document embeddings are not tracked. Web search uses credits, not tokens.
- Tracking starts when this version first runs; there is no backfill.

## Quota

| Provider | What is shown |
| --- | --- |
| Gemini | Unavailable. The API reports no remaining quota or rate limits; see Google AI Studio. |
| Tavily | Account plan credits from `GET https://api.tavily.com/usage`. Hidden in `oidc` mode (account-wide figures). |

The dashboard also counts your calls refused with a rate-limit error. No token balance is ever derived.

## Storage

A SQLite file, `USAGE_DB_PATH` (default `backend/data/usage.db`). The documents database is not touched. It holds owner
id, execution and conversation ids, agent, provider, model, token counts, outcome and times; no message text. If the
file cannot be written, usage is kept in memory and the dashboard says so. There is no automatic deletion.

**Containers:** without a mounted volume the file is lost on every redeploy. The deployment files were not changed.

## API

All need the same authentication as other private routes and return only the caller's rows.

- `GET /api/usage/summary`
- `GET /api/usage/agents`
- `GET /api/usage/history?bucket=day|week|month&tz_offset_minutes=330&limit=14`
- `GET /api/usage/executions?limit=20&offset=0&conversation_id=...`
- `GET /api/agents` (purpose, description, provider, models, enabled; enabled follows server configuration)

In `dev_header` mode there is no user identity, so all clients of that server share one usage record.
Direct calls (`/api/chat`, `/api/research`, `/api/documents/ask`) count tokens but are not listed as executions.

## Tests

`backend/tests/test_usage.py` and `mobile/tests/usage.test.mjs`. There are no component rendering or device tests.
