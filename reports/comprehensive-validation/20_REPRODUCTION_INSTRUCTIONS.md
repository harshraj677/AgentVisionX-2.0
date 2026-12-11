# 20. Reproduction instructions

Environment used: Windows 11 10.0.26300, Python 3.13.7 (`backend/.venv`), Node 22.19, Docker 29.8.2, Tesseract 5.4.0,
Microsoft Edge. Paths below are relative to `agentvision-x/`. `H` = `reports/comprehensive-validation/harness`.
`PY` = the backend virtual environment's Python.

## Disposable database (never point tests at your own)

```bash
docker run -d --name avx-audit-pg -e POSTGRES_PASSWORD=audit_throwaway -e POSTGRES_DB=avx_test -p 127.0.0.1:5544:5432 pgvector/pgvector:pg17
export TEST_DATABASE_URL=postgresql://postgres:audit_throwaway@127.0.0.1:5544/avx_test
```

## Existing suites

```bash
cd backend && python -m pytest -q -p no:cacheprovider -rs          # leave TEST_DATABASE_URL unset
cd backend && python -m pytest -q -p no:cacheprovider -m real_postgres   # with TEST_DATABASE_URL set
cd web    && npm test && npm run typecheck && npm run build
cd mobile && npm test && npm run typecheck && CI=1 npx expo export --platform android --output-dir <temp folder>
```

Run the web tests on their own: under heavy load two of them can exceed the 5 s test limit.

## Audit scenarios (no network, no keys)

```bash
cd backend && PY -m pytest -q -p no:cacheprovider ../H/test_audit_*.py --rootdir=../H -c pytest.ini
```

Expected today: 108 pass, 2 fail (COST-09, SEC-17). List the files one by one if your shell does not expand `*`.

## Server, load and browser tests (stand-in model)

```bash
PY H/live_server_tests.py                                  # starts and stops its own servers on port 8123
PY H/serve_fake.py <empty folder> --port 8000 --delay-ms 500    # leave running
cd web && npm run build && npx next start -p 3000               # leave running
<python with playwright> H/browser_tests.py
```

Use an empty data folder each time: the cost case expects no saved price.

## Benchmarks and checks

```bash
PY H/history_write_bench.py
PY H/baseline_tracing.py <folder with opentelemetry-sdk installed by pip --target>
PY -I H/paper_bench.py backend <output folder>
cd backend && PYTHONPATH=. python ../H/privacy_heldout.py
cd backend && python -m tests.privacy_corpus -v
PY H/secret_scan.py
```

## Container data volume

```bash
cd backend && docker build -t avx-audit-api .
docker volume create avx-audit-appdata
docker run -d --name avx-audit-api-1 -p 127.0.0.1:8765:8000 -v avx-audit-appdata:/srv/data avx-audit-api
# save a prompt (POST /api/prompts), remove the container, start a new one on the same volume, list prompts
```

## Real-provider experiments (**spend real quota**)

They need `GEMINI_API_KEY` and `TAVILY_API_KEY` in `backend/.env`. Call limits are in `H/live_common.py`.

```bash
PY H/live_routing.py        # 30 router calls; --smoke for a short check
PY H/live_executions.py     # full runs; optional first and last index
PY H/live_errors.py
PY H/live_bad_key_failover.py
PY H/live_documents.py      # needs the disposable database; --clean for the control run
```

Model answers, token counts and timings will differ between runs.

## Rebuild the matrix and raw data

Save runner output as `evidence/final_*_junit.xml`, then `PY H/build_matrix.py`.
