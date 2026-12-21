#!/usr/bin/env bash
# CI-only image qualification: no live data, credentials, deployment or publishing.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" = true && "${RUNNER_OS:-}" = Linux ]]
[[ "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]
[[ "$#" = 0 ]]
image=careerops-status-bridge:ci
base=docker.io/library/alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
scanner=ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
root=$(mktemp -d)
out="$PWD/bridge-image-artifact"
[[ ! -e "$out" && ! -L "$out" ]]
trap 'rm -rf -- "$root"' EXIT
mkdir -m 700 "$out" "$root/careerops"
# Exact official digest observed in the initial successful build (19 Dec 2026).
# Packages are resolved from signed release repos; archive retention, not rebuild,
# is the qualified deployment input.
[[ "$base" =~ ^docker\.io/library/alpine@sha256:[0-9a-f]{64}$ ]]
docker pull --platform linux/amd64 "$base"
cp infra/status-bridge/Dockerfile "$root/Dockerfile"
grep -Fx "FROM docker.io/library/alpine:3.25.1@${base#*@}" "$root/Dockerfile"
# Never pass a repo tree, dotfiles, .env, private profile or build secret as context.
for m in dashboard_activity dashboard_service dashboard_snapshot dashboard_web n8n_status_bridge status_http status_repository n8n_status_bridge_service; do
  install -m 644 "careerops/$m.py" "$root/careerops/$m.py"
done
sha256sum "$root/Dockerfile" "$root/careerops/"*.py | sed "s|$root/||" > "$out/source.sha256"
docker build --platform linux/amd64 --tag "$image" "$root"
image_id=$(docker image inspect --format '{{.Id}}' "$image")
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64 ]]
[[ "$(docker image inspect --format '{{.Config.User}}' "$image")" = 10001:10001 ]]
docker run --rm --pull never --network none --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint /sbin/apk "$image" --no-network info -v > "$out/apk-inventory.txt"
grep -q '^py3-psycopg2-' "$out/apk-inventory.txt"
grep -q '^python3-' "$out/apk-inventory.txt"
docker image save --output "$out/image.tar" "$image"
(
 cd "$out"
 sha256sum image.tar > image.tar.sha256
 printf '%s\n' "$image_id" > image.id
 printf '%s\n' "$base" > base.digest
 printf '%s\n' "$GITHUB_SHA" > source.revision
)
# Same severity gate as the existing image scanner; archive-only, no Docker socket.
docker pull --platform linux/amd64 "$scanner"
scanner_id=$(docker image inspect --format '{{.Id}}' "$scanner")
[[ "$scanner_id" =~ ^sha256:[0-9a-f]{64}$ ]]
# Retain the actual scanner identity and version with the report. No
# rescan can substitute for the original report against these exact bytes.
printf '%s\n' "$scanner" > "$out/scanner.digest"
printf '%s\n' "$scanner_id" > "$out/scanner.id"
docker run --rm --pull never --network none "$scanner" --version > "$out/scanner.version"
[[ -s "$out/scanner.version" ]]
scan_started=$(date -u +%FT%TZ)
rc=0
docker run --rm --pull never --mount "type=bind,source=$out,target=/scan,readonly" "$scanner" image \
  --input /scan/image.tar --scanners vuln --severity HIGH,CRITICAL --list-all-pkgs \
  --format json --exit-code 1 --no-progress > "$root/scan.json" || rc=$?
python3 - "$root/scan.json" <<'PY'
import json,sys
report=json.load(open(sys.argv[1]))
rows=[r for r in report.get("Results",[]) if r.get("Class")=="os-pkgs" and r.get("Type")=="alpine"]
assert rows
names={p.get("Name") for r in rows for p in r.get("Packages",[])}
assert {"python3","py3-psycopg2"} <= names, "Scanner OS coverage incomplete"
assert not any(v.get("Severity") in {"HIGH","CRITICAL"} for r in report.get("Results",[]) for v in (r.get("Vulnerabilities") or []))
PY
[[ "$rc" = 0 ]]
[[ "$(docker image inspect --format '{{.Id}}' "$scanner")" = "$scanner_id" ]]
# Only a validated report is retained. The artifact upload step runs only
# on success, after the smoke and all evidence hashes have been checked.
install -m 600 "$root/scan.json" "$out/scan.json"
printf 'started_utc=%s\ncompleted_utc=%s\nscanner=%s\nscanner_id=%s\nimage_id=%s\nsource_revision=%s\narguments=image --input /scan/image.tar --scanners vuln --severity HIGH,CRITICAL --list-all-pkgs --format json --exit-code 1 --no-progress\nexit_code=0\n' \
  "$scan_started" "$(date -u +%FT%TZ)" "$scanner" "$scanner_id" "$image_id" "$GITHUB_SHA" > "$out/scan-metadata.txt"
(
 cd "$out"
 sha256sum -c image.tar.sha256
 sha256sum image.tar image.tar.sha256 image.id base.digest source.revision source.sha256 apk-inventory.txt \
   scanner.digest scanner.id scanner.version scan.json scan-metadata.txt > qualification.sha256
)
echo "PASS: exact bridge candidate image, Alpine package scan, no HIGH/CRITICAL"
bash scripts/ci-status-bridge-smoke.sh "$image"
[[ "$(docker image inspect --format '{{.Id}}' "$image")" = "$image_id" ]]
(cd "$out" && sha256sum -c qualification.sha256)
echo "PASS: scanned and smoke-tested bridge image $image_id; candidate only, not deployed"
