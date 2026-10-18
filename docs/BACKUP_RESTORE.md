# Backup and Restore (documents database)

Status: the **backup** commands below were run once in Phase 8.16 against `agentvision` (read-only on the database) and produced a valid custom-format dump whose table of contents lists the expected tables, indexes and the `vector` extension. A **restore rehearsal** was then run on 2026-10-18 into scratch database `avx_restore_test` on `avx-pg-test` (see "Rehearsal record" below): schema, migrations, pgvector and the HNSW index restored correctly. It proves the *procedure and the schema*, **not** recovery of real documents: the live database held 0 documents, 0 chunks and 0 events at that time, so no row data has ever been restored and verified. Repeat the rehearsal once real documents exist.

## 1. What holds the data

| Item | Value (inspected 2026-10-18) |
|---|---|
| Container | `agentvision-pg` (image `pgvector/pgvector:pg17`, PostgreSQL 17.11, restart policy `unless-stopped`) |
| Database | `agentvision` (user `postgres`) |
| Named volume | `agentvision-pg`, mounted at `/var/lib/postgresql/data` |
| Host port | `127.0.0.1:5432` (not reachable from the LAN) |
| Extensions / migrations | `vector` 0.8.7; `001_documents.sql`, `002_indexing_lease.sql` applied |
| Contents at inspection | 0 documents, 0 chunks, 0 events; database size about 8 MB |
| Everything the app needs besides the database | `backend/.env` (secrets: keep in a password manager, **never** in the same place as the dumps) and the phone's per-install scope key (lost with app data; see the checklist) |

Not part of this project, never touch: `qbite-mongo`, `piston_api`, `xrepo3_postgres_data`. `avx-pg-test` (volume is anonymous) is the disposable test server: it holds `avx_test*` databases and is the right place for a restore rehearsal.

Use logical backups (`pg_dump`), not copies of the volume: a copy of a running database's files is not guaranteed consistent, and the volume lives inside Docker Desktop's virtual disk.

## 2. Back up

Dumps contain document text and embeddings (sensitive). Store them **outside the repository** (for example `D:\AgentVisionX-backups\`, a folder you create yourself, on an encrypted drive or inside an encrypted archive). `*.dump` and `backups/` are git-ignored as a safety net, but do not rely on that.

```powershell
$dir   = "D:\AgentVisionX-backups"                      # outside the repo; create it first
$stamp = Get-Date -Format yyyyMMdd-HHmmss
$env:DUMP = "$dir\agentvision-$stamp.dump"
# cmd.exe does the redirect so PowerShell does not re-encode the binary stream. The dump streams straight to the host:
# nothing is written inside the container. No password is typed or printed (the official image trusts local-socket connections).
cmd /c 'docker exec agentvision-pg pg_dump -U postgres -d agentvision -Fc --no-password > "%DUMP%"'
"exit=$LASTEXITCODE"
```

Verify the file (all three must hold; otherwise treat the backup as failed and delete the file):

```powershell
$f = Get-Item $env:DUMP
$f.Length                                                    # must be > 0 (about 13 KB for the empty schema)
[Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($f.FullName)[0..4])   # must print PGDMP
(Get-FileHash $f -Algorithm SHA256).Hash                     # write it down next to the file
cmd /c 'docker exec -i avx-pg-test pg_restore --list < "%DUMP%"' | Select-String "TABLE DATA"   # lists rag_* tables and schema_migrations
Remove-Item Env:DUMP
```

`pg_restore --list` only reads the dump's table of contents; it writes nothing to any database. Run it on `avx-pg-test` (same major version) so the production container is not involved.

When: before every migration, before upgrading the image, before deleting or recreating anything, and on a schedule you choose (none exists today; there is no automated backup). Keep at least the last few and one off-machine copy.

## 3. Restore rehearsal (into a scratch database, never into `agentvision`)

Target: a **new** database on the **test server** `avx-pg-test`, named `avx_restore_test`. Creating it is a write to a persistent Docker volume, so do it only deliberately. `agentvision-pg` is never a restore target in this procedure.

```powershell
# 3.1 Create the scratch database (fails safely if the name already exists; do not reuse an existing database).
docker exec avx-pg-test psql -U postgres -X -c "CREATE DATABASE avx_restore_test"

# 3.2 Restore. --exit-on-error stops at the first problem; --no-owner avoids role mismatches. Nothing else is touched.
$env:DUMP = "D:\AgentVisionX-backups\agentvision-<stamp>.dump"
cmd /c 'docker exec -i avx-pg-test pg_restore -U postgres -d avx_restore_test --no-owner --exit-on-error < "%DUMP%"'
"exit=$LASTEXITCODE"
```

Verify the restored copy (3.3). Run the same count queries on the source (read-only: `docker exec -e PGOPTIONS="-c default_transaction_read_only=on" agentvision-pg psql -U postgres -d agentvision ...`) and compare:

```powershell
docker exec avx-pg-test psql -U postgres -d avx_restore_test -X -A -t `
  -c "select 'pgvector', extversion from pg_extension where extname='vector'" `
  -c "select 'migration', name, applied_at from schema_migrations order by 2" `
  -c "select 'documents', status, count(*) from rag_documents group by status" `
  -c "select 'chunks', count(*) from rag_chunks" `
  -c "select 'embedding_column', format_type(atttypid, atttypmod) from pg_attribute where attrelid='rag_chunks'::regclass and attname='embedding'" `
  -c "select 'cosine_works', ('[1,0,0]'::vector <=> '[0,1,0]'::vector)" `
  -c "select 'hnsw_index', indexname from pg_indexes where tablename='rag_chunks' order by 2"
```

Expected: `vector` version present, both migrations (`001_documents.sql`, `002_indexing_lease.sql`), document and chunk counts equal to the source, column type `vector(768)` (or your `EMBEDDING_DIMENSIONS`), cosine distance `1`, and the `rag_chunks_embedding_hnsw` index. Note: the live database currently has **no documents**, so row counts prove nothing yet; repeat the rehearsal once real documents exist (or against a dump of `avx_test` after its tests, which do contain rows).

Optional deeper check, still on the scratch database only: point a second backend at it (`DATABASE_URL` set in that terminal only, port 8001) and run `python -m app.db.migrate --status` (expect "nothing (up to date)"). Never put the scratch URL in `backend/.env`; the test guard (`tests/pg_guard.py`) treats names containing `test` as test databases, which is one reason for the name `avx_restore_test`.

Record the result in `docs/RELEASE_CHECKLIST.md` (section 2) with the date. Until then: **NOT TESTED**.

### Rehearsal record (2026-10-18)

| Item | Result |
|---|---|
| Target | container `avx-pg-test` (127.0.0.1:5433, PostgreSQL 17.11), new database `avx_restore_test`; did not exist beforehand |
| Dump | custom format, 13,027 bytes, header `PGDMP`, SHA-256 `19A7F8AD...097844` (unchanged since it was taken); kept outside the repo |
| `CREATE DATABASE` / `pg_restore --no-owner --exit-on-error` | exit 0 / exit 0, no warnings |
| Tables | `rag_chunks, rag_document_events, rag_document_pages, rag_documents, rag_meta, schema_migrations`: identical to source |
| Migrations | `001_documents.sql`, `002_indexing_lease.sql` with identical `applied_at`: identical to source |
| pgvector / column / index | 0.8.7; `embedding vector(768)`; HNSW index `rag_chunks_embedding_hnsw`; `<=>` cosine operator works (`[1,0,0]` vs `[0,1,0]` = 1); an ordered cosine query runs |
| Row counts (documents / pages / chunks / events / meta / migrations) | 0 / 0 / 0 / 0 / 1 / 2 on both source and restore |
| Not covered | restoring real document rows and embeddings; restoring from an off-machine copy; timing at realistic size |

`avx_restore_test` was deliberately left in place for inspection. Drop it only as in section 4.

## 4. Cleanup of the scratch database (needs explicit confirmation)

Only the scratch database is dropped, only on the test server, and only after you have confirmed its name:

```powershell
docker exec avx-pg-test psql -U postgres -X -A -t -c "select datname from pg_database where datname = 'avx_restore_test'"   # must print exactly that name
# Confirm in writing ("drop avx_restore_test on avx-pg-test") before running the next line.
docker exec avx-pg-test psql -U postgres -X -c "DROP DATABASE avx_restore_test"
```

Never run `DROP DATABASE` on `agentvision-pg`, never `docker rm`/`docker volume rm` the `agentvision-pg` volume, and never use `docker compose down -v` or `docker system prune --volumes` on this machine: they would delete other projects' data too.

## 5. Real recovery (only for an actual loss; stop and plan first)

Restoring over the real database is destructive and is **not** part of this phase. If it is ever needed: stop the backend, take a fresh dump of whatever remains, restore into a *new* database name, verify as in 3.3, then switch `DATABASE_URL` to it (or rename databases during a maintenance window). Do not `DROP` the damaged database until the restored one has been verified by use.
