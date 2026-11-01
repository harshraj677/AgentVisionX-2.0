# Deployment: AWS Lightsail (single instance)

Status: the backend hardening, Docker stack, backup scripts and CI are in the repository and were verified locally
(see "Verification record"). **Nothing has been created in AWS yet.** Mobile Auth0 login is not implemented yet and is
needed before the app can talk to a production (oidc) backend.

## Architecture

```
Android app --HTTPS--> Caddy (Let's Encrypt, :80/:443) --> FastAPI (uvicorn, 1 worker, :8000, internal)
                                                              |
                                                       PostgreSQL 17 + pgvector (internal only, volume `pgdata`)
```

* One Lightsail Linux instance (Mumbai, `ap-south-1`), Docker + Compose. Only ports 22 (restricted to your IP), 80 and 443 open.
* No load balancer, NAT gateway or RDS. Cheapest design that satisfies the app (the Presidio/spaCy privacy engine needs about 1 GB of RAM).
* One worker on purpose: the rate limiter and model-availability tracker are in-process. Scaling out requires moving them to a shared store.
* Database roles: `postgres` (superuser, admin/backup only), `agentvision_owner` (runs migrations), `agentvision_app` (data access only, used by the API).
* Logs go to CloudWatch Logs through Docker's `awslogs` driver (needs an instance IAM-style credential, see below). Logs carry paths, status codes and request IDs, never tokens, bodies or file names.

## Security controls in code (all tested: `backend/tests/test_hardening.py`, `test_auth.py`)

| Control | Where |
|---|---|
| Verified RS256 token on every private route; owner = verified user ID; `X-Document-Scope` ignored | `app/auth/` |
| `/docs`, `/openapi.json` off; `/health`, `/api/ready` status only | oidc mode |
| `dev_header` refused unless `ENVIRONMENT=development`; production requires `ALLOWED_HOSTS` | `app/core/config.py` |
| Rate limits: per IP (all routes, health exempt), tighter per IP and per verified user on chat/research/documents/optimize/privacy; 429 + `Retry-After` | `app/core/hardening.py` |
| Security headers on every response; HSTS in production | `app/main.py` |
| Trusted-host check, request-size limits (200 KB JSON, 10 MB upload, Caddy 11 MB cap), generic 500s | `app/main.py`, `app/core/errors.py` |
| Non-root container, DB and API not published, least-privilege DB role | Dockerfile, compose, `db-init/` |
| AI keys only in server environment; mobile bundle holds none | by design |

Known limits: the limiter resets on restart and is per process; the privacy detector is heuristic; CORS is irrelevant for the native app.

## Manual actions (cannot be automated by Claude)

1. **AWS**: create an IAM user (not root) for the CLI; set a billing budget alert; confirm in *Billing > Credits* which services your credits cover.
2. **Auth0**: follow `AUTH0_SETUP.md` with Android package `com.harshraj.agentvisionx`. Callback / logout URL:
   `agentvisionx://<AUTH0_DOMAIN>/android/com.harshraj.agentvisionx/callback`. Share domain, API audience and client ID (public values only).
3. **Expo**: create an account and run `eas login`.
4. **Approve** the cost estimate below before any resource is created.

## First-time server setup (after approval)

1. Create the instance (Ubuntu 24.04, 2 GB plan, ap-south-1) and attach a **static IP**. Open 80/443 publicly, 22 to your IP only.
2. `API_HOST` = static IP with dashes + `.nip.io` (for 13.233.10.20 use `13-233-10-20.nip.io`).
3. Install Docker, clone the repo to `/opt/agentvision`, copy `deploy/.env.production.example` to `deploy/.env.production`, fill it (generate passwords with `openssl rand -hex 24`), `chmod 600` it.
4. `cd /opt/agentvision/deploy && docker compose --env-file .env.production up -d --build`
   (database init, migrations as `agentvision_owner`, API, Caddy). Caddy fetches the certificate on first request.
5. Cron for backups (see `scripts/backup.sh`). Store the passphrase file outside the repo and keep a copy in your password manager.
6. Verify: `curl https://$API_HOST/health` and `/api/ready` return `{"status":"ok"...}`.

Migrating to a real domain: add an A record to the static IP, change `API_HOST`, `docker compose up -d`. Update the app's API URL and Auth0 allowed URLs.

## Updating

Push to `main`. CI (`.github/workflows/ci.yml`) runs backend tests, builds the image and runs mobile typecheck/tests. If it passes
and the repository variable `DEPLOY_ENABLED=true`, `deploy-backend.yml` SSHes to the server, takes an encrypted backup, rebuilds,
migrates and runs a smoke test. Required secrets (environment `production`): `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`; variable `API_URL`.
Migrations are additive-only by convention; review any migration that drops or rewrites data before merging.

## Backups

`deploy/scripts/backup.sh`: encrypted (AES-256) `pg_dump`, verified, 7 daily + 4 weekly, optional copy to S3 (`BACKUP_S3_URI`).
`deploy/scripts/restore.sh`: restores only into a scratch database, never over the live one. Rehearse it once real documents exist.
Also enable Lightsail automatic snapshots (about $0.05/GB-month) as a second layer.

## Cost estimate (ap-south-1, USD, list prices from memory: re-check on the Lightsail pricing page before approving)

| Item | Monthly |
|---|---|
| Lightsail Linux instance, 2 GB RAM / 2 vCPU / 60 GB SSD / 3 TB transfer | about $12 |
| Static IP (free while attached to an instance) | $0 |
| Lightsail snapshot, about 5 GB to start | about $0.25 |
| CloudWatch Logs (low volume, first 5 GB/month free) | $0 to $1 |
| Let's Encrypt certificate, nip.io hostname | $0 |
| Auth0 free plan (up to 25,000 monthly active users) | $0 |
| Budget alerts | $0 |
| **Total** | **about $12.50 to $13.50** |

* $120 of credits covers about 8 to 9 months at this rate, if they apply to Lightsail (to be confirmed in your Billing console). The $20 Bedrock credit applies to Bedrock only; this app uses Gemini, so it would go unused.
* Not included: Gemini and Tavily usage (billed by Google/Tavily, separate from AWS), EAS (free tier covers a limited number of builds per month).
* Avoided on purpose: NAT Gateway (about $35+), Application Load Balancer (about $18+), RDS (about $15+ for the smallest instance with storage), second environments.
* After credits end, or if you forget to delete it, the instance keeps billing about $12/month. Stopping an instance still bills; only deleting it stops charges. Delete snapshots and static IPs you no longer use (an unattached static IP is charged).
* Data transfer beyond the plan allowance is billed per GB; at this app's scale it will not be reached.
