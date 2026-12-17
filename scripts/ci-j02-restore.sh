#!/usr/bin/env bash
# Synthetic CI-only proof that the business database is independently recoverable.
set -euo pipefail
umask 077
test "${GITHUB_ACTIONS:-}" = true
test "${COMPOSE_PROJECT_NAME:-}" = careerops-j02-ci
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
dc=(docker compose -p careerops-j02-ci exec -T postgres)
psql() { "${dc[@]}" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres "$@"; }
"${dc[@]}" pg_dump -U postgres -d careerops -Fc > "$work/careerops.dump"
test -s "$work/careerops.dump"
psql -d postgres -c "CREATE DATABASE careerops_restore OWNER careerops_owner;"
psql -d postgres -c "REVOKE ALL ON DATABASE careerops_restore FROM PUBLIC; GRANT CONNECT ON DATABASE careerops_restore TO careerops_runtime;"
"${dc[@]}" pg_restore -U postgres -d careerops_restore --exit-on-error < "$work/careerops.dump"
for table in schema_migrations tenants profiles offers offer_sources applications reservations audit; do
  # The table names are constants in this script, not input.
  original=$(psql -d careerops -c "SELECT count(*) FROM careerops.$table")
  restored=$(psql -d careerops_restore -c "SELECT count(*) FROM careerops.$table")
  test "$original" = "$restored"
done
query="SELECT md5(string_agg(to_jsonb(r)::text, ',' ORDER BY tenant_id,request_id)) FROM careerops.reservations r;"
test "$(psql -d careerops -c "$query")" = "$(psql -d careerops_restore -c "$query")"
test "$(psql -d careerops_restore -c "SELECT count(*) FROM careerops.reservations WHERE mode <> 'simulation' OR outcome <> 'simulated'")" = 0
test "$(psql -d careerops_restore -c "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner WHERE n.nspname='careerops' AND p.prosecdef AND r.rolsuper")" = 0
if psql -d careerops_restore -c "SET ROLE careerops_runtime; SELECT * FROM careerops.profiles;" 2>"$work/denied"; then
  echo "Restored role unexpectedly allowed raw reads"; exit 1
fi
grep -q 'permission denied' "$work/denied"
psql -d careerops_restore -c "SET ROLE careerops_runtime; SELECT careerops.simulation_status('00000000-0000-4000-8000-000000000001')->>'applications_sent';" | grep -Fx 0
echo "PASS: business database restored independently, reservation integrity and restricted privileges preserved"
