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
# Qualify grouped migration in a disposable separate Compose project is costly.
# Prove the same SQL transaction on the current fixture database with an outer rollback.
python3 - <<'PY' | psql -d careerops
from pathlib import Path
print("SET ROLE careerops_owner; BEGIN;")
for p in ("migrations/003_cv_documents.sql","migrations/004_simulation_ledger.sql"):
    s=Path(p).read_text().splitlines()
    assert s.count("BEGIN;")==1 and s.count("COMMIT;")==1 and s[-1]=="COMMIT;"
    print("\n".join(l for l in s if l not in {"BEGIN;","COMMIT;"}))
print("ROLLBACK;")
PY
test "$(psql -qAt -d careerops -c 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations')" = '{1,2}'
test "$(psql -qAt -d careerops -c "SELECT to_regclass('careerops.cv_documents') IS NULL AND to_regclass('careerops.simulation_ledger') IS NULL")" = t
echo "PASS: grouped 003/004 transaction rollback"
bash scripts/apply-j04-j05.sh careerops-j02-ci
PYTHONPATH="$PWD/integration:$PWD" python3 -m unittest discover -s integration_j04 -v
# J05 now exercises real PDFs in the disposable CI environment.
sudo apt-get update -qq
sudo apt-get install -y python3-reportlab fonts-dejavu-core python3-psycopg2
PYTHONPATH="$PWD/integration:$PWD" /usr/bin/python3 -m unittest discover -s integration_j05 -v
PYTHONPATH="$PWD/integration:$PWD/integration_j05:$PWD" /usr/bin/python3 -m unittest discover -s integration_j10 -v
PYTHONPATH="$PWD/tests:$PWD" /usr/bin/python3 -m unittest discover -s integration_j10_archive -v
bash scripts/ci-j02-encrypted.sh
bash scripts/scan-images.sh postgres


