#!/usr/bin/env bash
# Run only after main certification and an independently copied pre-migration archive.
# Requires trusted administrator. No data deletion, rebuild, pull or service recreation.
set -euo pipefail
umask 077
[[ $EUID = 0 && $# = 2 ]] || { echo "Usage: sudo bash scripts/migrate-j02-vps.sh APPROVED_SHA PRE_BACKUP_SHA256" >&2; exit 2; }
expected=$1
prehash=$2
[[ "$expected" =~ ^[0-9a-f]{40}$ && "$prehash" =~ ^[0-9a-f]{64}$ ]]
cd /home/careerops/apps/CareerOps
# Check Git as the deployment account, without refreshing the index as root.
git_check() { sudo -H -u careerops -- git --no-optional-locks "$@"; }
test "$(git_check rev-parse HEAD)" = "$expected"
test -z "$(git_check status --porcelain)"
export COMPOSE_PROJECT_NAME=careerops TMPDIR=/dev/shm
# Check the administrator's prior independently copied backup by its digest.
# The operator must compare the same digest on the PC; this is not remote verification.
found=0
for f in /var/lib/careerops/backups/*.age /home/careerops/careerops-backups/*.age; do
  [[ -f "$f" ]] || continue
  if [[ "$(sha256sum "$f" | cut -d ' ' -f1)" = "$prehash" ]]; then found=1; break; fi
done
test "$found" = 1
curl -fsS http://127.0.0.1:5678/healthz/readiness >/dev/null
test -f /usr/local/libexec/careerops-backup.sh
test -f /etc/systemd/system/careerops-backup.service
test -d /var/lib/careerops/backups
# Serialize against both old and new backup scripts using their existing lock.
(
  flock -n 9
  # Refuse pre-existing or partial database state BEFORE touching the installed service.
  test "$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d postgres -c "SELECT count(*) FROM pg_database WHERE datname='careerops'")" = 0
  test "$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d postgres -c "SELECT count(*) FROM pg_roles WHERE rolname IN ('careerops_owner','careerops_runtime')")" = 0
  # Install compatible script BEFORE the new database exists.
  staged=$(mktemp /usr/local/libexec/.careerops-backup.XXXXXXXX)
  install -o root -g root -m 755 scripts/backup.sh "$staged"
  bash -n "$staged"
  mv -T "$staged" /usr/local/libexec/careerops-backup.sh
  # Once migration starts, a missing/partial business DB must fail backup loudly.
  install -d -o root -g root -m 755 /etc/careerops
  install -o root -g root -m 644 /dev/null /etc/careerops/require-business-backup
  bash scripts/provision-business.sh careerops
  test "$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'SELECT count(*) FROM careerops.tenants')" = 0
) 9<.env
# Test through the actual existing scheduled service (uses new script).
systemctl start careerops-backup.service
test "$(systemctl show -p Result --value careerops-backup.service)" = success
test "$(systemctl show -p ExecMainStatus --value careerops-backup.service)" = 0
journalctl -u careerops-backup.service -n 20 --no-pager
docker compose ps
curl -fsS http://127.0.0.1:5678/healthz/readiness
echo
echo "PASS: migration and scheduled dual backup; copy and restore new archive before importing profile"
