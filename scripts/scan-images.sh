#!/usr/bin/env bash
# Full scan of the exact images already present in the local Docker engine.
# No builds/pulls of target images, no socket passed to scanner, no exceptions.
set -euo pipefail
umask 077
scanner='ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
if [[ $# -ne 1 || ( "$1" != postgres && "$1" != n8n ) ]]; then
  echo "Usage: bash scripts/scan-images.sh postgres|n8n" >&2
  exit 2
fi
service=$1
image=$(docker compose config --format json | SERVICE="$service" python3 -c 'import json,os,sys; print(json.load(sys.stdin)["services"][os.environ["SERVICE"]]["image"])')
image_id=$(docker image inspect --format '{{.Id}}' "$image")
[[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" == linux/amd64 ]]
echo "Scanning $service $image ($image_id)"
archive=$(mktemp -d)
trap 'rm -rf "$archive"' EXIT
docker image save --output "$archive/image.tar" "$image"
if [[ "$service" == postgres ]]; then
  docker run --rm --entrypoint sh "$image" -ec '
    test "$(readlink /usr/local/bin/gosu)" = /sbin/su-exec
    apk info -e su-exec >/dev/null
    test -s /lib/apk/db/installed
    test "$(gosu postgres id -u)" = "$(id -u postgres)"
    postgres --version
  '
  python3 scripts/assert-postgres-image.py "$archive/image.tar"
fi
docker run --rm --mount "type=bind,source=$archive,target=/scan,readonly" "$scanner" image --input /scan/image.tar --scanners vuln --severity HIGH,CRITICAL --exit-code 1 --no-progress
[[ "$(docker image inspect --format '{{.Id}}' "$image")" == "$image_id" ]]
echo "PASS: $service exact image $image_id"
