#!/usr/bin/env bash
# Synthetic data only. Run in disposable CI runner from repo root.
set -euo pipefail
umask 077
work=$(mktemp -d)
restore_project=careerops-restore-ci
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -f "$work/restore.env" ]]; then
    docker compose --env-file "$work/restore.env" -p "$restore_project" down -v --remove-orphans >/dev/null || rc=1
  fi
  docker compose down -v --remove-orphans >/dev/null || rc=1
  rm -rf -- "$work"
  exit "$rc"
}
trap cleanup EXIT
docker compose config --quiet
docker compose up -d --wait --wait-timeout 360
curl --fail --silent --show-error http://127.0.0.1:5678/healthz/readiness >/dev/null
# DB must have no host binding; n8n must bind only loopback.
[[ -z "$(docker compose port postgres 5432 2>/dev/null || true)" ]]
[[ "$(docker compose port n8n 5678)" == "127.0.0.1:5678" ]]
# Test real application credentials over TCP, and least privilege.
docker compose exec -T postgres sh -ec '
  export PGPASSWORD="$N8N_DB_PASSWORD"
  flags=$(psql -h 127.0.0.1 -U n8n_app -d n8n -Atc "SELECT concat(rolsuper::int, rolcreatedb::int, rolcreaterole::int, rolreplication::int) FROM pg_roles WHERE rolname=current_user")
  test "$flags" = 0000
  psql -h 127.0.0.1 -U n8n_app -d n8n -v ON_ERROR_STOP=1 -c "CREATE TABLE ci_backup_probe (value text); INSERT INTO ci_backup_probe VALUES (chr(115)||chr(121)||chr(110)||chr(116)||chr(104)||chr(101)||chr(116)||chr(105)||chr(99));" >/dev/null
'
docker compose exec -T n8n sh -ec 'printf synthetic > /home/node/.n8n/ci-backup-probe'
age-keygen -o "$work/identity" >/dev/null 2>&1
recipient=$(age-keygen -y "$work/identity")
bash scripts/backup.sh "$recipient" "$work/backup.age"
bash scripts/restore-new.sh "$work/backup.age" "$work/identity" "$restore_project" "$work/restore.env"
cmp -s .env "$work/restore.env"
dc=(docker compose --env-file "$work/restore.env" -p "$restore_project")
[[ "$("${dc[@]}" exec -T postgres psql -U postgres -d n8n -Atc "SELECT value FROM ci_backup_probe")" == synthetic ]]
[[ "$("${dc[@]}" run --rm --no-deps -T --entrypoint cat n8n /home/node/.n8n/ci-backup-probe)" == synthetic ]]
# The fixture contains no active workflows. Start explicitly on a different port.
N8N_LOCAL_PORT=5679 "${dc[@]}" up -d --wait --wait-timeout 360
curl --fail --silent --show-error http://127.0.0.1:5679/healthz/readiness >/dev/null
curl --fail --silent --show-error --retry 20 --retry-connrefused --retry-delay 2 http://127.0.0.1:5678/healthz/readiness >/dev/null
echo "PASS: readiness, least privilege, local binding, encrypted backup, isolated restore and restart."
