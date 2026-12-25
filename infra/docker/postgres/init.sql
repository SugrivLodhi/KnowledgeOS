-- Runs once on first container start (as the superuser / owner role).
-- Creates the non-owner application role used at runtime so Postgres RLS is enforced.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'knowledgeos_app') THEN
    CREATE ROLE knowledgeos_app LOGIN PASSWORD 'knowledgeos_app' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END$$;

CREATE DATABASE knowledgeos_test;
GRANT CONNECT ON DATABASE knowledgeos TO knowledgeos_app;
GRANT CONNECT ON DATABASE knowledgeos_test TO knowledgeos_app;

\connect knowledgeos_test
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
