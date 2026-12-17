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
phase="compose configuration"
trap 'printf "FAIL phase: %s (line %s)\n" "$phase" "$LINENO" >&2' ERR
docker compose config --quiet
phase="build PostgreSQL candidate"
docker compose build --pull postgres
phase="pull exact n8n candidate"
docker compose pull n8n
phase="initial startup"
docker compose up -d --no-build --wait --wait-timeout 360
curl --fail --silent --show-error http://127.0.0.1:5678/healthz/readiness >/dev/null
phase="host port isolation"
# Inspect actual Docker port mappings. EXPOSE without publication can be null.
docker inspect --format '{{json .NetworkSettings.Ports}}' "$(docker compose ps -q postgres)" | python3 -c 'import json,sys; p=json.load(sys.stdin); assert not any(p.values()), "PostgreSQL port published"'
docker inspect --format '{{json .NetworkSettings.Ports}}' "$(docker compose ps -q n8n)" | python3 -c 'import json,sys; p=json.load(sys.stdin); assert p.get("5678/tcp")==[{"HostIp":"127.0.0.1","HostPort":"5678"}], "Unexpected n8n port bindings"; assert all(not v for k,v in p.items() if k!="5678/tcp"), "Extra published port"'
echo "PASS: host port isolation"
phase="database privilege and fixture"
# The service must actually run PostgreSQL as the non-root postgres UID.
docker compose exec -T postgres sh -ec 'test "$(awk "/^Uid:/{print \$2}" /proc/1/status)" = "$(id -u postgres)"'
# Test real application credentials over TCP, and least privilege.
docker compose exec -T postgres sh -ec '
  export PGPASSWORD="$N8N_DB_PASSWORD"
  flags=$(psql -h 127.0.0.1 -U n8n_app -d n8n -Atc "SELECT concat(rolsuper::int, rolcreatedb::int, rolcreaterole::int, rolreplication::int) FROM pg_roles WHERE rolname=current_user")
  test "$flags" = 0000
  psql -h 127.0.0.1 -U n8n_app -d n8n -v ON_ERROR_STOP=1 -c "CREATE TABLE ci_backup_probe (value text); INSERT INTO ci_backup_probe VALUES (chr(115)||chr(121)||chr(110)||chr(116)||chr(104)||chr(101)||chr(116)||chr(105)||chr(99));" >/dev/null
'
echo 'PASS: database privilege and fixture'
phase="encrypted backup"
docker compose exec -T n8n sh -ec 'printf synthetic > /home/node/.n8n/ci-backup-probe'
age-keygen -o "$work/identity" >/dev/null 2>&1
recipient=$(age-keygen -y "$work/identity")
# An expected but missing business DB must never generate a successful incomplete archive.
if CAREEROPS_REQUIRE_BUSINESS=1 bash scripts/backup.sh "$recipient" "$work/missing.age"; then
  echo "Unexpected incomplete backup"; exit 1
fi
test ! -e "$work/missing.age"
curl -fsS --retry 30 --retry-all-errors --retry-delay 2 http://127.0.0.1:5678/healthz/readiness >/dev/null
echo "PASS: missing required business database rejected and n8n recovered"
bash scripts/backup.sh "$recipient" "$work/backup.age"
phase="isolated restore"
bash scripts/restore-new.sh "$work/backup.age" "$work/identity" "$restore_project" "$work/restore.env"
cmp -s .env "$work/restore.env"
dc=(docker compose --env-file "$work/restore.env" -p "$restore_project")
[[ "$("${dc[@]}" exec -T postgres psql -U postgres -d n8n -Atc "SELECT value FROM ci_backup_probe")" == synthetic ]]
[[ "$("${dc[@]}" run --rm --no-deps -T --entrypoint cat n8n /home/node/.n8n/ci-backup-probe)" == synthetic ]]
echo 'PASS: restored fixture and encryption key'
phase="restart checks"
# The fixture contains no active workflows. Start explicitly on a different port.
N8N_LOCAL_PORT=5679 "${dc[@]}" up -d --wait --wait-timeout 360
curl --fail --silent --show-error http://127.0.0.1:5679/healthz/readiness >/dev/null
curl --fail --silent --show-error --retry 20 --retry-connrefused --retry-delay 2 http://127.0.0.1:5678/healthz/readiness >/dev/null
echo "PASS: readiness, least privilege, local binding, encrypted backup, isolated restore and restart."
phase="security scan of the same images used for integration"
for service in postgres n8n; do bash scripts/scan-images.sh "$service"; done
