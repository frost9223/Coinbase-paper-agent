-- REVIEW ONLY: no hosted execution without separate authorization.
-- Collision, backup, Data API exposure and privilege checks are prerequisites.
-- No credentials or changes to existing public objects.
BEGIN;
CREATE ROLE north_signal_migrator NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE ROLE north_signal_app NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA north_signal AUTHORIZATION north_signal_migrator;
REVOKE ALL ON SCHEMA north_signal FROM PUBLIC, anon, authenticated, service_role, north_signal_app;
COMMIT;
-- Runtime grants are deferred to the existing approved application migration.
