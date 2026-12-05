# Web application

A Next.js app in `web/`, beside `backend/` and `mobile/`. It is a browser client of the same FastAPI backend: no second
agent engine, registry or API. The mobile app is unchanged by it.

## Layout

| Path | Contents |
| --- | --- |
| `web/src/app/` | Pages: Overview, Chat, Executions (+ trace), Workflow, Agents (+ detail), Analytics, Usage, Settings |
| `web/src/components/` | Shell, workflow graph (React Flow), trace view, chat run card, charts, Markdown, UI parts |
| `web/src/lib/` | API client, live updates, chat state, sign-in config |
| `@/…` imports | Types and pure logic taken from `mobile/` (event handling, reconnect, view models). Not copied |

Because of those shared imports, **build from the repository checkout**: `web/` cannot be built on its own, and a change
to `mobile/types` or `mobile/services` affects both apps. Run both test suites after such a change.

UI parts are small Tailwind components in the shadcn style; the shadcn CLI was not used.

## Run locally (Windows PowerShell)

```powershell
# 1. Backend (as in the main README; use the port you put in web\.env.local)
cd backend
.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# 2. Web
cd web
copy .env.example .env.local   # then edit NEXT_PUBLIC_API_URL
npm install
npm run dev                    # http://localhost:3000
# or a production build: npm run build; npm start

# 3. Mobile (unchanged)
cd mobile
npx expo start
```

Node 22 or newer. `NEXT_PUBLIC_*` values are compiled in: restart or rebuild after changing them.

**Origin.** The backend must list the web app's origin in `CORS_ORIGINS` (`http://localhost:3000` is in the default). If
your `backend/.env` sets `CORS_ORIGINS`, add it there. Opening the web app from another device means adding that origin
too, and setting `NEXT_PUBLIC_API_URL` to an address that device can reach.

**WebSocket.** Derived from the API address (`http` → `ws`, `https` → `wss`). A reverse proxy must pass the upgrade and
the `Sec-WebSocket-Protocol` header, and should not log that header (it carries the sign-in token).

## Sign-in (Auth0)

Without the three `NEXT_PUBLIC_AUTH0_*` values there is no sign-in; use that only with a `dev_header` backend.

1. Auth0 dashboard → Applications → Create → **Single Page Application** (separate from the mobile "Native" app).
2. Allowed Callback URLs, Allowed Logout URLs, Allowed Web Origins: `http://localhost:3000`.
3. Enable Refresh Token Rotation. On the API (your audience), enable Allow Offline Access.
4. `web/.env.local`: `NEXT_PUBLIC_AUTH0_DOMAIN`, `..._CLIENT_ID`, `..._AUDIENCE` (same audience as the backend).
5. Backend: `AUTH_MODE=oidc` with the matching `AUTH_ISSUER` and `AUTH_AUDIENCE`.

The app is a public client (PKCE, no secret). Tokens are held in memory, not `localStorage`; after a page reload the
session is restored from Auth0, which some browsers' cookie blocking can prevent (you then sign in again).

## Backend additions made for the web app

- `GET /api/executions`: the caller's executions still in memory, with query, status, agents, usage and error.
- WebSocket sign-in for browsers: subprotocols `agentvision.v1` and `bearer.<token>`. Only the first is echoed. The
  `Authorization` header still works.
- `http://localhost:3000` added to the default `CORS_ORIGINS`.
- Tavily quota is cached for 60 seconds.

## What the data means

- Traces and queries live in server memory (1 hour by default, 200 executions, lost on restart). Older rows come from
  the usage record, which has no text and no trace.
- Overview and Analytics charts that need single runs use the latest 100 recorded executions.
- Chat history is in the browser (`localStorage`), not on the server, and is not shared with the phone.
- Replies are not streamed word by word; agent progress is live.
- Token and quota rules are in [USAGE.md](USAGE.md).

## Security notes

- In `dev_header` mode there is no identity: anyone who can reach the backend port can now **list** recent queries.
  Do not expose a development backend beyond a network you trust.
- Model output is rendered without raw HTML or images.
- No Content-Security-Policy yet; add one before any public deployment.

## Tests

```powershell
cd web; npm run typecheck; npm test; npm run build
```

`web/tests/web.test.tsx` uses a stubbed backend and recorded executions. It does not check visual layout or real Auth0.

## Recommendation: durable history (not built)

For production, store executions, events and conversations in the existing PostgreSQL, keyed by owner, written by the
execution service; keep the current API shapes and add paging. Decide first how long query and reply text may be kept,
because that changes the current privacy position (no text on disk). It needs a reviewed migration. The usage SQLite
file should move to the same database, or be given a persistent volume.

## Not done

Deployment (no web Dockerfile or hosting), CI for `web/`, per-user token limits, server-side conversation history.
