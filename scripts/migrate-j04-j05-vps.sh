#!/usr/bin/env bash
# Grouped additive J04/J05 schema upgrade. No live collection or sending; no data deletion.
set -euo pipefail
umask 077
[[ $EUID = 0 && $# = 2 ]] || { echo "Usage: sudo bash scripts/migrate-j04-j05-vps.sh APPROVED_SHA PRE_BACKUP_SHA256" >&2; exit 2; }
expected=$1
prehash=$2
[[ "$expected" =~ ^[0-9a-f]{40}$ && "$prehash" =~ ^[0-9a-f]{64}$ ]]
cd /home/careerops/apps/CareerOps
# Check Git as the deployment account, without refreshing the index as root.
git_check() { sudo -H -u careerops -- git --no-optional-locks "$@"; }
test "$(git_check rev-parse HEAD)" = "$expected"
test -z "$(git_check status --porcelain)"
export COMPOSE_PROJECT_NAME=careerops TMPDIR=/dev/shm
found=0
for f in /var/lib/careerops/backups/*.age /home/careerops/careerops-backups/*.age; do
  [[ -f "$f" ]] || continue
  if [[ "$(sha256sum "$f" | cut -d ' ' -f1)" = "$prehash" ]]; then found=1; break; fi
done
test "$found" = 1
test -e /etc/careerops/require-business-backup
test -f /usr/local/libexec/careerops-backup.sh
test -f /etc/systemd/system/careerops-backup.service
curl -fsS http://127.0.0.1:5678/healthz/readiness >/dev/null
psql() { docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres "$@"; }
(
  flock -n 9
  test "$(psql -d careerops -c 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations')" = '{1,2}'
  test "$(psql -d careerops -c "SELECT count(*) FROM careerops.tenants WHERE mode<>'simulation' OR live_consent OR NOT emergency_stop")" = 0
  # New backup supports schemas 002 through 004; install BEFORE upgrading.
  staged=$(mktemp /usr/local/libexec/.careerops-backup.XXXXXXXX)
  install -o root -g root -m 755 scripts/backup.sh "$staged"
  bash -n "$staged"
  mv -T "$staged" /usr/local/libexec/careerops-backup.sh
  before=$(psql -d careerops -c "SELECT md5(coalesce(string_agg(to_jsonb(p)::text, ',' ORDER BY tenant_id,version),'')) FROM careerops.profiles p")
  bash scripts/apply-j04-j05.sh careerops
  test "$(psql -d careerops -c 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations')" = '{1,2,3,4}'
  test "$(psql -d careerops -c "SELECT md5(coalesce(string_agg(to_jsonb(p)::text, ',' ORDER BY tenant_id,version),'')) FROM careerops.profiles p")" = "$before"
  test "$(psql -d careerops -c 'SELECT (SELECT count(*) FROM careerops.cv_documents)+(SELECT count(*) FROM careerops.cv_artifacts)+(SELECT count(*) FROM careerops.simulation_ledger)')" = 0
  echo "PASS: migrations 003 and 004, existing profiles preserved"
) 9<.env
systemctl start careerops-backup.service
test "$(systemctl show -p Result --value careerops-backup.service)" = success
test "$(systemctl show -p ExecMainStatus --value careerops-backup.service)" = 0
journalctl -u careerops-backup.service -n 15 --no-pager
curl -fsS http://127.0.0.1:5678/healthz/readiness
echo
echo "PASS: J04/J05 schema upgraded and encrypted backup created; externalize before further changes"
