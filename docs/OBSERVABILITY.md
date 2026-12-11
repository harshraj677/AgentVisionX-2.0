# Observability, evaluation and cost

History, replay, the Prompt Playground, agent performance, evaluations and cost estimates. They run on the same
orchestration, five-agent registry and sign-in as the rest of the app. Nothing here is a second way to run agents.

## Stored data

| File | Holds | Text? |
| --- | --- | --- |
| `backend/data/usage.db` (as before) | tokens and statuses per call, execution and agent | No |
| `backend/data/history.db` (new) | execution snapshots and events; saved prompts, datasets, evaluation results, prices, budgets | **Yes** |

**This changes the earlier privacy position:** query and reply text is now written to disk. It is the same
privacy-checked text the API already returns. Text refused by the input privacy gate is never written, and saved prompts
and datasets pass the same gate.

- `HISTORY_ENABLED=false` stores nothing; replay then works only for runs still in memory, and the Playground,
  Evaluations, Performance and Cost screens report that history is off.
- `HISTORY_RETENTION_DAYS` (default 90, `0` keeps everything) removes old **runs and events** when a new run starts.
  Prompts, datasets, evaluation results, prices and budgets are kept.
- `HISTORY_DB_PATH` (default `data/history.db`). Schema changes are additive and versioned (`PRAGMA user_version`).
  PostgreSQL and the usage file's tables are unchanged.
- To start over, stop the server and delete `history.db`. Back it up like any file containing user text.

## Who can see what

- `AUTH_MODE=oidc`: every record belongs to the signed-in user. Web and phone signed in as the same user see the same
  runs.
- `AUTH_MODE=dev_header` (no identity): the server's own computer sees everything; another device sees only what it
  started from its own address. `DEV_LAN_SHARED_HISTORY=true` shares everything with every device that can reach the
  port, for example to see web runs on your phone on a trusted network. Prices and budgets can only be changed from
  the server's computer.
- The usage summary (counts and token totals, no text) is visible as before.

## Replay

Open **Execution Replay**, or **Replay** on a trace. It rebuilds the run from its recorded events with the same code
that handles live updates, and calls no model or search. Gaps over 3 seconds are shortened during playback. If events
are missing, it stops there and says so.

## Prompt Playground

"Task type" or the checkboxes choose among Search, Research and Analysis; Writing and Quality always run, and Research
brings Search. Choosing agents skips the router's model call. A run is linked to a saved version only if the editor
still holds that version's exact text. The quality verdict is the Quality Agent's opinion.

API: `GET|POST /api/prompts`, `POST /api/prompts/{id}/versions`, `GET /api/prompts/{id}/runs`. Running is
`POST /api/executions` with `agents`, and optionally `origin: "playground"` and `prompt_version_id`.

## Agent performance

`GET /api/performance/agents?since&until&source&category` counts the stored multi-agent runs (newest 2000).
Success rate is completed / (completed + failed). Tokens average only the passes that reported usage. Timeouts include
attempts that were retried. There is no quality or accuracy score.

## Evaluations

A dataset is up to 50 questions, each with an optional expected answer and required phrases. A run executes each one
through the agents, one at a time; **every question costs real provider calls**. One evaluation per user at a time.

| Result | Kind |
| --- | --- |
| completion, duration, tokens, agents | recorded fact |
| required phrases, citation checks | fixed rule |
| word overlap with the expected answer | fixed rule; a rough signal, **not correctness** |
| relevance, factual consistency, completeness, citation quality (1-5) | **model-assisted, not ground truth**; optional, one extra call per case |

API under `/api/evaluations`: `datasets`, `datasets/{id}/runs`, `runs/{id}`, `runs/{id}/cancel`.

## Estimated cost (Usage → Estimated cost)

`estimate = input tokens x input price + billed output tokens x output price`, prices in USD per million tokens.
Billed output is the larger of the reported output tokens and (total − input), so tokens such as thinking that appear
only in the total are not missed.

- **No prices ship with the app.** Add them on the screen (with their source and start date) from your provider's
  pricing page, or set `MODEL_PROFILES` (undated).
- Each call uses the newest entered price in force on its date, in your local time zone.
- A call without reported usage or without a price is listed as unknown, never counted as zero.
- Discounts, free tiers, caching, search (Tavily) and embedding fees are not included. **It is not an invoice.**
- Budgets are per current day, week or month, and only warn.

API: `GET /api/cost`, `POST /api/cost/prices`, `POST /api/cost/budgets`.

## Execution list

`GET /api/executions` now reads history and accepts `limit` (≤200), `offset`, `workflow`, `status`, `since`, `until`.
New response fields: `total`, `persisted`, `retention_days`, and `source` per row. On the phone: Conversations →
server icon.

## Limitations

- One server process. SQLite is not meant for several instances.
- A run cut off by a restart shows as interrupted only after 11 minutes; until then it reads as running.
- Evaluations running during a restart are marked interrupted and are not resumed.
- No screen to delete saved prompts, datasets or prices.
- The compose file keeps `data/` in the `appdata` volume. It is not part of the database backup. `history.db` runs in WAL mode: copy it with its `-wal` file, or with SQLite's own backup while the server is stopped.
- The web Content-Security-Policy allows inline scripts (needed by Next.js without per-request nonces).
- Not verified: Auth0 web sign-in against a real tenant, and the new phone screen on a device.

## Tests

```powershell
cd backend; .venv\Scripts\python.exe -m pytest -q
cd ..\web; npm run typecheck; npm test; npm run build
cd ..\mobile; npm run typecheck; npm test
```

These use fake models and search. Real-provider checks are manual and spend quota.
