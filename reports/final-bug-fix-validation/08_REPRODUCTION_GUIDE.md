# Reproduction guide

Windows 11, Python 3.13.7 (`backend/.venv`), Node 22.19, Docker, Tesseract, Microsoft Edge. Run from `agentvision-x/`.
`PY` = `backend/.venv/Scripts/python`, `F` = `reports/final-bug-fix-validation`, `A` = `reports/comprehensive-validation/harness`.
Use only a throwaway database. Set `AUDIT_EVIDENCE=<full path>/F/evidence` so the earlier reports are not overwritten.

## Suites

```bash
docker run -d --name avx-final-pg -e POSTGRES_PASSWORD=<throwaway> -e POSTGRES_DB=avx_test -p 127.0.0.1:5544:5432 pgvector/pgvector:pg17

cd backend && python -m pytest -q -rs --junitxml=../F/evidence/final_backend_junit.xml          # TEST_DATABASE_URL unset
cd backend && TEST_DATABASE_URL=<throwaway url> python -m pytest -q -m real_postgres
cd backend && RUN_REAL_PROVIDER_TESTS=1 python -m pytest -q -m real_providers                    # spends real quota
cd web    && npm test && npm run typecheck && npm run build
cd mobile && npm test && npm run typecheck && CI=1 npx expo export --platform android --output-dir <temp folder>
cd backend && python -m tests.privacy_corpus -v
```

## Scenarios, server, load, browser (stand-in model)

```bash
cd backend && PY -m pytest -q -p no:cacheprovider ../A/test_audit_*.py --rootdir=../A -c pytest.ini
PY A/live_server_tests.py                                   # restart, reconnect, load; port 8123
PY F/harness/load_errors.py F/evidence/load_errors.json 5
PY A/serve_fake.py <empty folder> --port 8000 --delay-ms 700   # leave running
cd web && npm run build && npx next start -p 3000              # leave running
<python with playwright> A/browser_tests.py
<python with playwright> F/harness/browser_extra.py
```

Stop your own dev servers first: these use ports 3000 and 8000.

## Datasets and live checks

```bash
cd F/datasets && sha256sum -c FROZEN.sha256                 # datasets unchanged since written
PY F/harness/eval_filter.py <dev|heldout> <out.json>
PY F/harness/eval_names.py  <dev|heldout> <out.json>
PY F/harness/live_injection.py <dev|heldout> <out.json> [--no-filter] [--ids a,b]      # real Gemini
PY F/harness/provider_matrix.py <out.json> [--real-gemini]
DATABASE_URL=<throwaway url> PY -m app.db.migrate           # from backend/, once, throwaway database only
PY F/harness/live_end_to_end.py                             # real Gemini and Tavily; throwaway database
```

Never run the migration or the end-to-end check with your own `DATABASE_URL`. Live answers and timings differ between runs.

## Operations

- Image and volume: `docker build -t avx-final-api:local backend`, run with `-v <volume>:/srv/data`, save a prompt
  (`POST /api/prompts`), replace the container, list prompts.
- Backup drill: run `deploy/scripts/backup.sh` and `restore.sh` with `BACKUP_DIR`, `BACKUP_PASSPHRASE_FILE` (Windows-style
  path) and `COMPOSE` set to a wrapper that maps `exec -T db <cmd>` to `docker exec -i <throwaway container> <cmd>`.
- Secret scan: `PY A/secret_scan.py`.
- Matrix: `PY F/harness/build_final_matrix.py` (reads `F/evidence/`; `operations.json` holds the operations results).

## Evidence names

`before_*` / `after_*`: old and new behaviour. `repeat_*`: repeated attacks. `final_*`: final suite output.
`live_end_to_end_run1..3.json`: earlier runs kept on purpose.
