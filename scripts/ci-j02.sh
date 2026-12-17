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
# Check wrong database guard before provisioning.
if psql -d n8n < migrations/001_persistence.sql; then echo "Unexpected migration into n8n"; exit 1; fi
bash scripts/provision-business.sh careerops-j02-ci
migrate() { { echo 'SET ROLE careerops_owner;'; cat migrations/001_persistence.sql; } | psql -d careerops; }
if migrate; then echo "Unexpected repeated migration"; exit 1; fi
python3 -m unittest discover -s integration -v
bash scripts/ci-j02-restore.sh
# Upgrade only the disposable database, with J02 test data still present.
{ echo 'SET ROLE careerops_owner;'; cat migrations/002_offer_observations.sql; } | psql -d careerops
if { echo 'SET ROLE careerops_owner;'; cat migrations/002_offer_observations.sql; } | psql -d careerops; then
  echo "Unexpected repeated migration 002"; exit 1
fi
PYTHONPATH="$PWD/integration:$PWD" python3 -m unittest discover -s integration_j03 -v
{ echo 'SET ROLE careerops_owner;'; cat migrations/003_cv_documents.sql; } | psql -d careerops
PYTHONPATH="$PWD/integration:$PWD" python3 -m unittest discover -s integration_j04 -v
{ echo 'SET ROLE careerops_owner;'; cat migrations/004_simulation_ledger.sql; } | psql -d careerops
PYTHONPATH="$PWD/integration:$PWD" python3 -m unittest discover -s integration_j05 -v
bash scripts/ci-j02-encrypted.sh
bash scripts/scan-images.sh postgres
