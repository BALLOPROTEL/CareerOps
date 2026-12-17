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
# n8n's pinned DHI runtime has an Alpine 3.24 base but no standard release marker.
# Keep the original full scan above; additionally require explicit Alpine coverage.
if [[ "$service" == n8n ]]; then
  [[ "$image" == 'docker.n8n.io/n8nio/n8n:3.7.1@sha256:79fc8a8535736dcfec4435737a6ff263282f2ebae19cd9cf53505fff2dd439f6' ]] || {
    echo "Review upstream OS provenance before changing the pinned n8n image." >&2; exit 1;
  }
  docker run --rm --entrypoint sh "$image" -ec '
    if test -r /etc/os-release; then cat /etc/os-release; fi
    if test -s /lib/apk/db/installed; then echo "APK inventory present"; fi
  '
  # Capture the report even if the scanner finds vulnerabilities; never suppress failure.
  rc=0
  docker run --rm --mount "type=bind,source=$archive,target=/scan,readonly" "$scanner" image --input /scan/image.tar --distro alpine/3.24 --scanners vuln --severity HIGH,CRITICAL --list-all-pkgs --format json --exit-code 1 --no-progress > "$archive/os-report.json" || rc=$?
  python3 scripts/assert-n8n-os-coverage.py "$archive/os-report.json"
  [[ "$rc" == 0 ]]
fi
[[ "$(docker image inspect --format '{{.Id}}' "$image")" == "$image_id" ]]
echo "PASS: $service exact image $image_id"
