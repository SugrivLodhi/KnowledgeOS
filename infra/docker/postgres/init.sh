#!/bin/sh
# Runs once on first container start (as the superuser / owner role).
# Creates the non-owner application role used at runtime so Postgres RLS is enforced.
#   APP_DB_PASSWORD  password for knowledgeos_app (dev default: knowledgeos_app)
#   CREATE_TEST_DB   "true" (dev default) also creates knowledgeos_test for the test suite
set -e
APP_DB_PASSWORD="${APP_DB_PASSWORD:-knowledgeos_app}"
CREATE_TEST_DB="${CREATE_TEST_DB:-true}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  -v app_password="$APP_DB_PASSWORD" -v db="$POSTGRES_DB" <<'SQL'
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
SELECT format(
  'CREATE ROLE knowledgeos_app LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE',
  :'app_password')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'knowledgeos_app') \gexec
SELECT format('GRANT CONNECT ON DATABASE %I TO knowledgeos_app', :'db') \gexec
SQL

if [ "$CREATE_TEST_DB" = "true" ]; then
  psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
CREATE DATABASE knowledgeos_test;
GRANT CONNECT ON DATABASE knowledgeos_test TO knowledgeos_app;
\connect knowledgeos_test
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
SQL
fi
