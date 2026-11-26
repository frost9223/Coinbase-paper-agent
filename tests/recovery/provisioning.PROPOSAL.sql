-- REVIEW ONLY: no hosted execution without separate authorization.
-- Collision, backup, Data API exposure and privilege checks are prerequisites.
-- No credentials or changes to existing public objects.
BEGIN;
CREATE ROLE north_signal_migrator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE north_signal_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
-- Run as the project's non-superuser postgres administrator (PostgreSQL 16+).
-- Schema ownership requires SET permission; keep it transaction-local in effect.
GRANT north_signal_migrator TO postgres WITH SET TRUE, INHERIT FALSE, ADMIN FALSE;
CREATE SCHEMA north_signal AUTHORIZATION north_signal_migrator;
SET LOCAL ROLE north_signal_migrator;
REVOKE ALL ON SCHEMA north_signal FROM PUBLIC, anon, authenticated, service_role, north_signal_app;
RESET ROLE;
REVOKE north_signal_migrator FROM postgres GRANTED BY postgres;
COMMIT;
-- Runtime grants are deferred to the existing approved application migration.
