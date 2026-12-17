#!/usr/bin/env bash
# Run from repository root; requires age. Destination must be outside Git.
set -euo pipefail
umask 077
if [[ $# != 2 ]]; then echo "Usage: bash scripts/backup.sh AGE_RECIPIENT OUTPUT.age" >&2; exit 2; fi
recipient=$1
output=$2
[[ ! -e "$output" && -f .env ]] || { echo "Output exists or .env missing" >&2; exit 1; }
command -v age >/dev/null
# Avoid capturing a backup of an already stopped/unhealthy service.
docker compose ps --status running --services | grep -qx n8n
work=$(mktemp -d)
restart=0
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$restart" = 1 ]]; then docker compose start n8n >/dev/null || rc=1; fi
  rm -rf -- "$work"
  exit "$rc"
}
trap cleanup EXIT
restart=1
docker compose stop n8n >/dev/null
cp -- .env "$work/config.env"
docker compose exec -T postgres pg_dump -U postgres -d n8n -Fc > "$work/n8n.dump"
docker compose run --rm --no-deps -T --entrypoint tar n8n -C /home/node/.n8n -cf - . > "$work/n8n-data.tar"
# age authenticates ciphertext; retain private decryption identity offline.
# Use a private staging file so a partial backup is never reported as complete.
tar -C "$work" -cf - config.env n8n.dump n8n-data.tar | age -r "$recipient" -o "$work/backup.age"
# noclobber protects a concurrently created destination.
(set -o noclobber; cat "$work/backup.age" > "$output")
echo "Encrypted backup created; copy it to independent storage and verify restoration."
