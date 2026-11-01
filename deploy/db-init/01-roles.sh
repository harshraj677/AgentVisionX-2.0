#!/bin/sh
# Runs once, on first initialisation of an EMPTY data directory only (never on an existing database).
# Creates a schema-owner role (runs migrations) and a least-privilege app role (data access only). pgvector is installed
# here, by the superuser, so neither application role needs superuser rights.
set -eu
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" <<SQL
CREATE EXTENSION IF NOT EXISTS vector;
CREATE ROLE agentvision_owner LOGIN PASSWORD '${OWNER_DB_PASSWORD}' NOSUPERUSER NOCREATEDB NOCREATEROLE;
CREATE ROLE agentvision_app   LOGIN PASSWORD '${APP_DB_PASSWORD}'   NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE ALL ON DATABASE ${POSTGRES_DB} FROM PUBLIC;
GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO agentvision_owner, agentvision_app;
ALTER SCHEMA public OWNER TO agentvision_owner;
GRANT USAGE ON SCHEMA public TO agentvision_app;
ALTER DEFAULT PRIVILEGES FOR ROLE agentvision_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO agentvision_app;
ALTER DEFAULT PRIVILEGES FOR ROLE agentvision_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO agentvision_app;
SQL
