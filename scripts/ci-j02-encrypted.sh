#!/usr/bin/env bash
# Synthetic CI-only encrypted v2 backup and isolated restore.
set -euo pipefail
umask 077
test "${GITHUB_ACTIONS:-}" = true
test "${COMPOSE_PROJECT_NAME:-}" = careerops-j02-ci
project=careerops-restore-j02-ci
work=$(mktemp -d)
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -f "$work/restore.env" ]]; then
    docker compose --env-file "$work/restore.env" -p "$project" down -v --remove-orphans >/dev/null || rc=1
  fi
  rm -rf "$work"
  exit "$rc"
}
trap cleanup EXIT
test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
test -z "$(docker volume ls -q --filter "label=com.docker.compose.project=$project")"
docker compose pull n8n
docker compose up -d --no-build --pull never --wait --wait-timeout 360 n8n
docker compose exec -T postgres psql -X -v ON_ERROR_STOP=1 -U postgres -d n8n -c 'CREATE TABLE ci_dual_probe(value text); INSERT INTO ci_dual_probe VALUES (chr(120));'
docker compose exec -T n8n sh -ec 'printf synthetic > /home/node/.n8n/ci-dual-probe'
command -v age-keygen
age-keygen -o "$work/identity" >/dev/null
recipient=$(age-keygen -y "$work/identity")
CAREEROPS_REQUIRE_BUSINESS=1 bash scripts/backup.sh "$recipient" "$work/both.age"
test -s "$work/both.age"
age -d -i "$work/identity" "$work/both.age" | tar -tf - > "$work/members"
test "$(sort "$work/members" | tr '\n' ' ')" = 'careerops.dump config.env n8n-data.tar n8n.dump '
bash scripts/restore-new.sh "$work/both.age" "$work/identity" "$project" "$work/restore.env"
cmp -s .env "$work/restore.env"
dc=(docker compose --env-file "$work/restore.env" -p "$project")
test -z "$("${dc[@]}" ps -q n8n)"
test "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d n8n -c 'SELECT value FROM ci_dual_probe')" = x
test "$("${dc[@]}" run --rm --no-deps -T --entrypoint cat n8n /home/node/.n8n/ci-dual-probe)" = synthetic
for table in schema_migrations tenants profiles offers offer_sources applications reservations audit offer_observations cv_documents cv_artifacts simulation_ledger; do
  q="SELECT md5(coalesce(string_agg(to_jsonb(t)::text, ',' ORDER BY to_jsonb(t)::text),'')) FROM careerops.$table t"
  original=$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "$q")
  restored=$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "$q")
  test "$original" = "$restored"
done
test "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE careerops_runtime; SELECT careerops.simulation_status('00000000-0000-4000-8000-000000000001')->>'applications_sent';")" = 0
if "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'SET ROLE careerops_runtime; SELECT * FROM careerops.profiles;' >/dev/null 2>&1; then
  echo "Restored permissions unsafe"; exit 1
fi
# Original synthetic reader has an actual LOGIN; restored identity is inert.
test "$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_status_reader' AND rolcanlogin AND rolpassword IS NOT NULL")" = 1
test "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_status_reader' AND NOT rolcanlogin AND rolpassword IS NULL")" = 1
test "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT has_database_privilege('careerops_status_reader','careerops','CONNECT');")" = t
test "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE careerops_status_reader; SELECT careerops.operator_simulation_status()->>'applications_sent';")" = 0
if "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'SET ROLE careerops_status_reader; SELECT * FROM careerops.profiles;' >/dev/null 2>&1; then
  echo "Restored status permissions unsafe"; exit 1
fi
q='SET ROLE careerops_status_reader; SELECT careerops.operator_dashboard_activity();'
original=$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "$q")
restored=$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "$q")
[[ "$original" = "$restored" ]]
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE careerops_status_reader; SELECT careerops.operator_dashboard_activity()->>'simulation_count';")" = 2 ]]
if "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'SET ROLE careerops_runtime; SELECT careerops.operator_dashboard_activity();' >/dev/null 2>&1; then
  echo "Restored activity permissions unsafe"; exit 1
fi
echo "PASS: bounded activity projection identical after restore; reader disabled, runtime denied"
# Bridge identity is independent and restored disabled, with only status EXECUTE.
[[ "$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_n8n_status_reader' AND rolcanlogin AND rolpassword IS NOT NULL")" = 1 ]]
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_n8n_status_reader' AND NOT rolcanlogin AND rolpassword IS NULL")" = 1 ]]
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT has_database_privilege('careerops_n8n_status_reader','careerops','CONNECT');")" = t ]]
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE careerops_n8n_status_reader; SELECT careerops.operator_simulation_status()->>'applications_sent';")" = 0 ]]
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member,m.roleid) WHERE r.rolname='careerops_n8n_status_reader';")" = 0 ]]
for statement in 'SELECT careerops.operator_dashboard_activity();' 'SELECT * FROM careerops.cv_documents;'; do
  if "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE careerops_n8n_status_reader; $statement" >/dev/null 2>&1; then
    echo "Restored bridge permissions unsafe"; exit 1
  fi
done
echo "PASS: independent n8n bridge ACL restored; NOLOGIN, no credential, dashboard and private data denied"
# CI alone enabled a synthetic TLS LOGIN; restoration must neutralize it.
[[ "$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_review_reader' AND rolcanlogin AND rolpassword LIKE 'SCRAM-SHA-256%';")" = 1 ]]
# Restore its exact three ACLs and tenant binding, no secret or broad role.
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_authid WHERE rolname='careerops_review_reader' AND NOT rolcanlogin AND rolpassword IS NULL")" = 1 ]]
[[ "$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid IN (m.member,m.roleid) WHERE r.rolname='careerops_review_reader';")" = 0 ]]
for function in operator_review_status operator_review_profile operator_review_document; do
  q="BEGIN READ ONLY; SET LOCAL ROLE careerops_review_reader; SELECT careerops.$function(); ROLLBACK;"
  original=$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "$q")
  restored=$("${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "$q")
  [[ "$original" = "$restored" && -n "$restored" ]]
  for role in careerops_status_reader careerops_n8n_status_reader careerops_runtime; do
    if "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE $role; SELECT careerops.$function();" >/dev/null 2>&1; then
      echo "Restored review wrapper exposed to another role"; exit 1
    fi
  done
done
for statement in 'SELECT * FROM careerops.cv_documents;' 'SELECT * FROM careerops.cv_artifacts;' 'SELECT last_value FROM careerops.offers_id_seq;' 'SELECT careerops.operator_dashboard_activity();' "SELECT careerops.approved_cv_document('00000000-0000-4000-8000-000000000001');"; do
  if "${dc[@]}" exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c "SET ROLE careerops_review_reader; $statement" >/dev/null 2>&1; then
    echo "Restored review permissions unsafe"; exit 1
  fi
done
echo "PASS: private composition reader restored NOLOGIN, exact tenant-only approved reads, other roles denied"
echo "PASS: tenant status ACL restored, reader disabled and no credential restored"
curl -fsS --retry 30 --retry-all-errors --retry-delay 2 http://127.0.0.1:5678/healthz/readiness
echo "PASS: encrypted dual database restore, all business rows, n8n fixture, settings, privileges and original readiness"


