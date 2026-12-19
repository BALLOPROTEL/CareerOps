#!/usr/bin/env bash
# CI-only image qualification: no live data, credentials, deployment or publishing.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" = true && "${RUNNER_OS:-}" = Linux ]]
[[ "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ ]]
[[ "$#" = 0 ]]
image=careerops-status-bridge:ci
base_tag=docker.io/library/alpine:3.25.1
scanner=ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
root=$(mktemp -d)
out="$PWD/bridge-image-artifact"
[[ ! -e "$out" && ! -L "$out" ]]
trap 'rm -rf -- "$root"' EXIT
mkdir -m 700 "$out" "$root/careerops"
# Resolve the official tag, then BUILD ONLY with the exact returned manifest digest.
# Include the digest, installed APK inventory, architecture and exact saved image
# ID in the artifact; never rebuild a different image on the VPS.
docker pull --platform linux/amd64 "$base_tag"
base=$(docker image inspect "$base_tag" --format '{{json .RepoDigests}}' | python3 -c 'import json,re,sys; v=[x for x in json.load(sys.stdin) if re.fullmatch(r"(?:docker.io/library/|library/)?alpine@sha256:[0-9a-f]{64}",x)]; assert len(v)==1; print("docker.io/library/"+v[0].split("/")[-1])')
[[ "$base" =~ ^docker\.io/library/alpine@sha256:[0-9a-f]{64}$ ]]
cp infra/status-bridge/Dockerfile "$root/Dockerfile"
# Never pass a repo tree, dotfiles, .env, private profile or build secret as context.
for m in dashboard_activity dashboard_service dashboard_snapshot dashboard_web n8n_status_bridge status_http status_repository n8n_status_bridge_service; do
  install -m 644 "careerops/$m.py" "$root/careerops/$m.py"
done
sha256sum "$root/Dockerfile" "$root/careerops/"*.py | sed "s|$root/||" > "$out/source.sha256"
docker build --platform linux/amd64 --build-arg "BASE_IMAGE=$base" --tag "$image" "$root"
image_id=$(docker image inspect --format '{{.Id}}' "$image")
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64 ]]
[[ "$(docker image inspect --format '{{.Config.User}}' "$image")" = 10001:10001 ]]
docker run --rm --pull never --network none --read-only --cap-drop ALL --security-opt no-new-privileges --entrypoint /sbin/apk "$image" info -v > "$out/apk-inventory.txt"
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
rc=0
docker run --rm --mount "type=bind,source=$out,target=/scan,readonly" "$scanner" image \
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
echo "PASS: exact bridge candidate image, Alpine package scan, no HIGH/CRITICAL"
bash scripts/ci-status-bridge-smoke.sh "$image"
[[ "$(docker image inspect --format '{{.Id}}' "$image")" = "$image_id" ]]
(cd "$out" && sha256sum -c image.tar.sha256)
echo "PASS: scanned and smoke-tested image $image_id; candidate only, not deployed"
