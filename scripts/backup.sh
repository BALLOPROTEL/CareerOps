#!/usr/bin/env bash
# Run from repository root; requires age. Destination must be outside Git.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then echo "Usage: bash scripts/backup.sh AGE_RECIPIENT OUTPUT.age" >&2; exit 2; fi
recipient=$1
output=$2
[[ ! -e "$output" && -f .env ]] || { echo "Output exists or .env missing" >&2; exit 1; }
command -v age >/dev/null
# A lock on the stable .env inode prevents overlapping backups.
exec 9<.env
flock -n 9 || { echo "Another backup is running" >&2; exit 1; }
# Avoid capturing a backup of an already stopped/unhealthy service.
docker compose ps --status running --services | grep -qx n8n
work=$(mktemp -d)
restart=0
staging=""
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$restart" = 1 ]]; then docker compose start n8n >/dev/null || rc=1; fi
  [[ -z "$staging" ]] || rm -f -- "$staging"
  rm -rf -- "$work"
  exit "$rc"
}
trap cleanup EXIT
restart=1
docker compose stop n8n >/dev/null
cp -- .env "$work/config.env"
docker compose exec -T postgres pg_dump -U postgres -d n8n -Fc > "$work/n8n.dump"
# Detect the business database, and fail closed once migration is expected.
business=$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d postgres -c "SELECT count(*) FROM pg_database WHERE datname='careerops'")
members=(config.env n8n.dump n8n-data.tar)
case "$business" in
  1)
    version=$(docker compose exec -T postgres psql -X -qAt -v ON_ERROR_STOP=1 -U postgres -d careerops -c 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations')
    [[ "$version" = "{1}" || "$version" = "{1,2}" || "$version" = "{1,2,3}" || "$version" = "{1,2,3,4}" ]] || { echo "Unsupported business schema" >&2; exit 1; }
    docker compose exec -T postgres pg_dump -U postgres -d careerops -Fc > "$work/careerops.dump"
    test -s "$work/careerops.dump"
    members+=(careerops.dump)
    ;;
  0) [[ "${CAREEROPS_REQUIRE_BUSINESS:-0}" != 1 && ! -e /etc/careerops/require-business-backup ]] || { echo "Required business database missing" >&2; exit 1; };;
  *) exit 1;;
esac
docker compose run --rm --no-deps --pull never -T --entrypoint tar n8n -C /home/node/.n8n -cf - . > "$work/n8n-data.tar"
# age authenticates ciphertext; retain private decryption identity offline.
# Use a private staging file so a partial backup is never reported as complete.
tar -C "$work" -cf - "${members[@]}" | age -r "$recipient" -o "$work/backup.age"
# Stage on the destination filesystem, then link atomically without overwriting.
staging=$(mktemp -- "$(dirname -- "$output")/.careerops-backup.XXXXXXXX")
cat "$work/backup.age" > "$staging"
ln -T -- "$staging" "$output"
echo "Encrypted backup created; members: ${members[*]}. Copy it to independent storage and verify restoration."
