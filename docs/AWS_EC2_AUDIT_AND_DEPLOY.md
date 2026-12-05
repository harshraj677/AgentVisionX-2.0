# AWS EC2 deployment: readiness audit and guide (ap-south-1)

Audit date: 2026-12-04. Nothing was deployed and no AWS resource was created. This guide targets **one EC2 instance with Docker Compose**; it replaces the Lightsail steps in [DEPLOYMENT.md](DEPLOYMENT.md) (the stack in `deploy/` is the same).

## 1. Verdict: NEEDS WORK

| Part | State |
|---|---|
| Server stack (API, PostgreSQL, Caddy) | Ready, verified locally |
| Mobile app against that server | Sign-in implemented and unit-tested; **not yet run on a device** |
| Source on the server | **Not ready**: the code to deploy is not on `origin/main` |

### Blockers

1. **Mobile sign-in: code added after this audit, not yet tested on a device.** It needs the Auth0 settings in [AUTH0_SETUP.md](AUTH0_SETUP.md) and an EAS build.
2. **Code not published.** The execution graph (Phase 1) is uncommitted, and the commit that added `deploy/` is on local branch `feature/phase-2-production-hardening`; `origin/main` is behind it. Commit, push and merge before the server clones.
3. **No Auth0 tenant values yet** (`AUTH_ISSUER`, `AUTH_AUDIENCE`). The API will not start without them.

### Fix before letting other people use it

- Turn **off public sign-up** in Auth0 (or allow-list users). Any valid token can spend your provider quota.
- Set spend limits or quotas on the Gemini and Tavily keys. Rate limits are per minute only; there is no daily per-user cap.
- Test on a physical phone. Add a privacy and data-retention statement before real users upload documents.

## 2. What was verified

| Check | Result |
|---|---|
| Backend tests, including real PostgreSQL + pgvector | 1439 passed |
| Mobile typecheck and tests | pass, 66 tests |
| Production compose stack, local, Caddy with a self-signed certificate | all services healthy |
| `/health`, `/api/ready` status only; `/docs`, `/openapi.json` 404; private routes 401 | pass |
| WebSocket through Caddy over `wss://`, no token | refused with close code 4401 |
| Restart of database and API | data and readiness kept |
| Encrypted backup, scratch restore, recovery into an empty database | pass |
| Database init script mounted without the executable bit (as on Linux) | roles created, not superuser |

Not verified: a real Let's Encrypt certificate, the CloudWatch log driver, an authenticated request or WebSocket stream against a real Auth0 token (covered by tests with fake keys only), real Gemini or Tavily calls, load, dependency vulnerability scan.

## 3. Changes made by this audit

| File | Change |
|---|---|
| `deploy/docker-compose.yml` | API no longer receives the database admin/owner passwords; migration gets `EMBEDDING_DIMENSIONS`; local log rotation; Caddy health check and waits for a healthy API |
| `deploy/Caddyfile` | Access logs drop request headers (they included `X-Document-Scope`) and mask record IDs; upstream timeout 100 s to 180 s |
| `backend/Dockerfile` | Incoming WebSocket messages capped at 4 KB |
| `deploy/scripts/backup.sh` | A failed `pg_dump` now fails the backup instead of saving a partial file |
| `deploy/scripts/restore.sh`, `backup.sh`, `.github/workflows/deploy-backend.yml` | Scripts are run with `sh` (they are committed without the executable bit) |
| `.gitignore` | Ignores `.backup-pass` |
| `mobile/services/validate.ts` and its test | Accepts the production `/health` reply; before, Settings reported a healthy server as "Not an AgentVision X backend" |

## 4. Findings

### Backend

- Startup loads the privacy model, then logs one content-free status line. Shutdown fails running executions visibly and closes the database pool.
- Development settings (`dev_header`, open docs, any host) are refused or overridden in production.
- Authentication: RS256 tokens checked for signature, issuer, audience and expiry on every private route; documents and executions are scoped to the user.
- Execution-ID access: in production an execution is readable only by its owner, over HTTP and WebSocket. ID-only access exists only in `dev_header` mode, which production refuses. It was kept for local development.
- CORS affects browsers only. Set `CORS_ORIGINS=` (empty) unless you ship a web build.
- API keys come from the environment, held as secret types. The mobile app holds none.
- Application logs carry codes, counts and request IDs, not prompts, document text or tokens. Uvicorn's access log (sent to CloudWatch) does include client IPs and record IDs.

### State lost on restart

| State | Effect |
|---|---|
| Executions (graph, logs, result), 1 hour TTL, 200 max | The app shows "execution not found" |
| Rate-limit counters | Reset |
| Model availability and latency figures | Rebuilt from new calls |
| Signing-key cache | Re-fetched |
| An indexing job in progress | Marked failed after the lease expires; retry it |

This is why the API runs with **one worker**. Do not scale it out without a shared store. The limit of 20 active executions is shared by all users.

### Database

- PostgreSQL 17 with pgvector. It stores documents, extracted text, chunks, embeddings and an audit trail.
- **Execution history is not stored in the database.** Chat history lives only on the phone.
- Migrations `001` and `002` run automatically in the one-shot `migrate` service. Persisting execution history would need a new table; that is new feature work.
- PostgreSQL in Compose is acceptable for a demo: persistent volume, no published port, separate low-privilege roles. Limits: one disk, no replica, no point-in-time recovery. With a nightly dump you can lose up to 24 hours.
- `EMBEDDING_DIMENSIONS` is fixed by the first migration.

### Docker

Production Dockerfile (non-root, health check) and Compose (health checks, restart policies, volumes, only 80/443 published) are ready. The image is about 820 MB; the idle API used about 160 MB. `caddy:2` and `pgvector:pg17` are floating tags.

### Mobile

- One URL source: `mobile/services/config.ts`, from `EXPO_PUBLIC_API_URL`. A URL saved in Settings overrides it, so reset it on test phones.
- The WebSocket URL is derived from it (`https` becomes `wss`). No change needed.
- Use `https://`. Android release builds block plain HTTP.
- If `EXPO_PUBLIC_API_URL` is missing at build time the app falls back to localhost. Set it in the EAS build environment.
- A URL typed in Settings without a scheme gets `http://`; type `https://` in full.

## 5. AWS resources and estimated cost

Prices are approximate and from memory. Check the AWS pricing pages before approving.

| Resource | Choice | About, USD/month |
|---|---|---|
| EC2 | `t3.small` (2 vCPU, 2 GB), Ubuntu 24.04 | 16 to 18 |
| EBS | 30 GB gp3, encrypted | 3 |
| Public IPv4 (Elastic IP) | 1 | 4 |
| CloudWatch Logs | low volume | 0 to 1 |
| S3 for backups | under 1 GB | under 1 |
| **Total** | | **about 23 to 27** |

Gemini, Tavily and EAS are billed separately. Lightsail (see `DEPLOYMENT.md`) is cheaper if EC2 is not a requirement. Not needed: load balancer, NAT gateway, RDS.

## 6. Deployment guide

Run these only after the blockers are cleared.

### 6.1 AWS setup (console, region ap-south-1)

1. Use an IAM user or Identity Center, not root. Create a budget alert.
2. IAM role for EC2, `agentvision-ec2`, with this policy (add `s3:PutObject` on your backup bucket if you use one). The API container **will not start** without log permissions.

   ```json
   {"Version":"2012-10-17","Statement":[{"Effect":"Allow",
     "Action":["logs:CreateLogGroup","logs:CreateLogStream","logs:PutLogEvents","logs:DescribeLogStreams"],
     "Resource":"arn:aws:logs:ap-south-1:*:log-group:/agentvision/*"}]}
   ```
3. Security group:

   | Port | Source | Purpose |
   |---|---|---|
   | 22 TCP | your IP/32 only | SSH |
   | 80 TCP | 0.0.0.0/0 | certificate issue and redirect |
   | 443 TCP | 0.0.0.0/0 | API and WebSocket |
   | 443 UDP | not needed | HTTP/3 is not published |

   Never open 5432 or 8000.
4. Launch: Ubuntu 24.04 x86_64, `t3.small`, 30 GB encrypted gp3, your key pair, the role and group above, IMDSv2 required.
5. Allocate an Elastic IP and attach it.

The GitHub Actions auto-deploy connects over SSH from changing GitHub addresses, which the rule above blocks. Leave `DEPLOY_ENABLED` unset and deploy by hand.

### 6.2 Server setup

```bash
ssh -i agentvision.pem ubuntu@<ELASTIC_IP>

sudo apt update && sudo apt -y upgrade
sudo apt -y install git unattended-upgrades
# swap, so the image build does not run out of memory
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab

# Docker from Docker's apt repository
sudo apt -y install ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt update && sudo apt -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker ubuntu && exit      # log in again
```

In `/etc/ssh/sshd_config.d/`, keep password login disabled (the Ubuntu AMI default).

### 6.3 Code and environment

```bash
sudo mkdir -p /opt/agentvision && sudo chown ubuntu:ubuntu /opt/agentvision
git clone <your repository URL> /opt/agentvision    # private repo: use a read-only deploy key
cd /opt/agentvision/deploy
cp .env.production.example .env.production && chmod 600 .env.production
nano .env.production
```

| Variable | Value |
|---|---|
| `API_HOST` | hostname only. No domain: Elastic IP with dashes plus `.nip.io`, for example `13-233-10-20.nip.io` |
| `POSTGRES_PASSWORD`, `OWNER_DB_PASSWORD`, `APP_DB_PASSWORD` | three different values from `openssl rand -hex 24` |
| `AUTH_ISSUER`, `AUTH_AUDIENCE` | from Auth0; the issuer keeps its trailing slash |
| `GEMINI_API_KEY`, `TAVILY_API_KEY` | production keys, separate from your development keys |
| `CORS_ORIGINS` | add as an empty value |

Set the database passwords before the first start. Changing them later does not change the existing database roles.

**Domain (optional):** create an A record for `api.yourdomain` pointing to the Elastic IP, then set `API_HOST` to it. Caddy obtains the certificate itself.

### 6.4 Start and check

```bash
docker compose --env-file .env.production up -d --build
docker compose --env-file .env.production ps
curl https://$(grep ^API_HOST .env.production | cut -d= -f2)/health      # {"status":"ok",...}
curl https://$(grep ^API_HOST .env.production | cut -d= -f2)/api/ready   # {"status":"ok"}
```

Then, from the signed-in app, run one chat and watch the execution graph finish: that checks authentication and the WebSocket together.

### 6.5 Operate

```bash
cd /opt/agentvision/deploy
alias dc='docker compose --env-file .env.production'
dc ps
dc restart api
dc up -d                       # apply .env.production changes (restart alone does not)
dc logs -f caddy db
aws logs tail /agentvision/api --follow --region ap-south-1   # API logs, from a machine with the AWS CLI
docker stats --no-stream; df -h; free -h
git pull && dc up -d --build   # update (back up first)
```

Never run `dc down -v`: it deletes the database and certificates.

Monitoring: CloudWatch alarms for EC2 status check failed and high CPU, an external uptime check on `/health`, and a weekly look at disk space (memory and disk need the CloudWatch agent to alarm on).

### 6.6 Backups

```bash
openssl rand -hex 32 > /opt/agentvision/.backup-pass && chmod 600 /opt/agentvision/.backup-pass   # keep a copy elsewhere
crontab -e
17 3 * * * cd /opt/agentvision/deploy && BACKUP_PASSPHRASE_FILE=/opt/agentvision/.backup-pass sh scripts/backup.sh >> /home/ubuntu/backup.log 2>&1
```

For off-instance copies install the AWS CLI and set `BACKUP_S3_URI` in the cron line. Also schedule EBS snapshots with Data Lifecycle Manager. Rehearse with `sh scripts/restore.sh <file>` (restores into a scratch database).

**Recovery on a new server:** complete 6.1 to 6.3 with an empty volume, then:

```bash
dc up -d db                    # creates the roles
openssl enc -d -aes-256-cbc -pbkdf2 -pass file:/opt/agentvision/.backup-pass -in <file> \
  | dc exec -T db pg_restore -U postgres -d agentvision --no-owner --role=agentvision_owner
dc up -d --build
```

One ignored error, `must be owner of extension vector` (a comment on the extension), is expected.

### 6.7 Mobile release

Set `EXPO_PUBLIC_API_URL=https://<API_HOST>` for the build (EAS environment variable or `mobile/.env`), then build. Changing the URL needs a new build, or the Settings override.
