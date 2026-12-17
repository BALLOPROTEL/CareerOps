#!/usr/bin/env bash
# CI runner only; refuses existing projects; never run against VPS data.
set -euo pipefail
export COMPOSE_PROJECT_NAME=careerops-j02-ci
test "${GITHUB_ACTIONS:-}" = true
for type in ps volume network; do
 case "$type" in
 ps) existing=$(docker ps -aq --filter label=com.docker.compose.project=careerops-j02-ci);;
 *) existing=$(docker "$type" ls -q --filter label=com.docker.compose.project=careerops-j02-ci);;
 esac
 test -z "$existing"
done
trap 'docker compose -p careerops-j02-ci down -v --remove-orphans' EXIT
python3 scripts/init-env.py
docker compose build --pull postgres
docker compose up -d --no-build --pull never --wait postgres
psql() { docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres "$@"; }
psql -d postgres -c "CREATE ROLE careerops_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;"
psql -d postgres -c "CREATE DATABASE careerops;"
psql -d careerops -c "REVOKE ALL ON DATABASE careerops FROM PUBLIC; GRANT CONNECT ON DATABASE careerops TO careerops_runtime; REVOKE CREATE ON SCHEMA public FROM PUBLIC;"
if psql -d n8n < migrations/001_persistence.sql; then echo "Unexpected migration into n8n"; exit 1; fi
psql -d careerops < migrations/001_persistence.sql
if psql -d careerops < migrations/001_persistence.sql; then echo "Unexpected repeated migration"; exit 1; fi
python3 -m unittest discover -s integration -v
bash scripts/scan-images.sh postgres
