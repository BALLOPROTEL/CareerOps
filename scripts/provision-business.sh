#!/usr/bin/env bash
# Additive provisioning only. No DROP, no real credentials, no n8n DDL.
set -euo pipefail
umask 077
[[ $# = 1 || $# = 3 ]] || { echo "Usage: provision-business.sh PROJECT [--empty ENVFILE]" >&2; exit 2; }
project=$1
case "$project" in
  careerops|careerops-j02-ci) [[ $# = 1 ]] ;;
  careerops-restore-*) [[ $# = 3 && "$2" = --empty && -f "$3" ]] ;;
  *) echo "Unexpected project" >&2; exit 1 ;;
esac
dc=(docker compose -p "$project")
if [[ $# = 3 ]]; then dc+=(--env-file "$3"); fi
psql() { "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres "$@"; }
# Refuse partial or pre-existing state; operator must reconcile, not delete.
test "$(psql -d postgres -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('careerops_owner','careerops_runtime')")" = 0
test "$(psql -d postgres -c "SELECT count(*) FROM pg_database WHERE datname='careerops'")" = 0
psql -d postgres <<'SQL'
CREATE ROLE careerops_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE careerops_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE careerops OWNER careerops_owner;
REVOKE ALL ON DATABASE careerops FROM PUBLIC;
GRANT CONNECT ON DATABASE careerops TO careerops_runtime;
SQL
psql -d careerops -c 'REVOKE CREATE ON SCHEMA public FROM PUBLIC;'
if [[ $# = 1 ]]; then
  { echo 'SET ROLE careerops_owner;'; cat migrations/001_persistence.sql; } | psql -d careerops
  test "$(psql -d careerops -c 'SELECT max(version) FROM careerops.schema_migrations')" = 1
fi
echo "PASS: business database provisioned ($project)"
