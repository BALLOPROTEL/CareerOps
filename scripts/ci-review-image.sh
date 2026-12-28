#!/usr/bin/env bash
# CI-only: no real source, candidate, credential, service publication or deployment.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" = true && "${RUNNER_OS:-}" = Linux ]]
[[ "${GITHUB_SHA:-}" =~ ^[0-9a-f]{40}$ && "$#" = 0 ]]
image=careerops-review:ci
base=docker.io/library/alpine@sha256:deacde40308b959536d03736c06b3d40e090189155a25fe244ec5c606cf9dc2e
scanner=ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36
root=$(mktemp -d)
out="$PWD/review-image-artifact"
[[ ! -e "$out" && ! -L "$out" ]]
trap 'rm -rf -- "$root"' EXIT
mkdir -m 700 "$out" "$root/careerops" "$root/scripts"
docker pull --platform linux/amd64 "$base"
cp infra/review-runtime/Dockerfile "$root/Dockerfile"
grep -Fx "FROM docker.io/library/alpine:3.25.1@${base#*@}" "$root/Dockerfile"
# Exact allowlist of transitive runtime modules; no repo tree, tests, fixtures,
# secrets or configuration in the context. Packages come from signed APK repos.
for m in review_runtime review_repository review_policy review_sources review_service review_http review_batch \
    batch cv_bundle cv_document cv_editorial cv_facts cv_message cv_pdf cv_store discovery domain persistence registry \
    dashboard_activity dashboard_service dashboard_snapshot dashboard_web n8n_status_bridge status_http status_repository n8n_status_bridge_service \
    lever_public smartrecruiters_public portal_feed portal_vault review_portal portal_runtime; do
  install -m 644 "careerops/$m.py" "$root/careerops/$m.py"
done
for m in mvp_review_dashboard review_archive; do
  install -m 644 "scripts/$m.py" "$root/scripts/$m.py"
done
sha256sum "$root/Dockerfile" "$root/careerops/"*.py "$root/scripts/"*.py | sed "s|$root/||" > "$out/source.sha256"
docker build --platform linux/amd64 --tag "$image" "$root"
image_id=$(docker image inspect --format '{{.Id}}' "$image")
[[ "$image_id" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$(docker image inspect --format '{{.Os}}/{{.Architecture}}' "$image")" = linux/amd64 ]]
[[ "$(docker image inspect --format '{{.Config.User}}' "$image")" = 10002:10002 ]]
docker image inspect --format '{{json .Config}}' "$image" | python3 -c '
import json,sys
c=json.load(sys.stdin)
assert c["User"]=="10002:10002" and not c.get("ExposedPorts") and not c.get("Volumes")
assert c["Entrypoint"]==["/usr/bin/python3","-I","-B","-c","import sys; sys.path.insert(0,\x27/opt/careerops\x27); from careerops.review_runtime import main; main()"]
assert not any(x.startswith("PG") or x.startswith("SSLKEYLOGFILE=") for x in c.get("Env") or [])
'
docker run --rm --pull never --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --entrypoint /sbin/apk "$image" --no-network info -v > "$out/apk-inventory.txt"
for pkg in python3 py3-psycopg2 py3-reportlab font-dejavu age; do grep -q "^$pkg-" "$out/apk-inventory.txt"; done
# Check the actual isolated portal dependency closure before spending time on
# the SQL/runtime recipe; no host collector worker is present in this image.
docker run --rm --pull never --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  --entrypoint /usr/bin/python3 "$image" -I -B -c "import sys; sys.path.insert(0,'/opt/careerops'); from careerops.portal_runtime import main; from careerops.smartrecruiters_public import SOURCES; assert len(SOURCES)==4"

# Scan and retain the same exact archive, not a reconstruction of the mutable APK dependencies.
docker image save --output "$out/image.tar" "$image"
(
 cd "$out"
 sha256sum image.tar > image.tar.sha256
 printf '%s\n' "$image_id" > image.id
 printf '%s\n' "$base" > base.digest
 printf '%s\n' "$GITHUB_SHA" > source.revision
)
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
assert {"python3","py3-psycopg2","py3-reportlab","font-dejavu","age"} <= names, "Scanner OS coverage incomplete"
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
echo "PASS: exact review candidate image, Alpine package scan, no HIGH/CRITICAL"
bash scripts/ci-review-image-smoke.sh "$image"
[[ "$(docker image inspect --format '{{.Id}}' "$image")" = "$image_id" ]]
(cd "$out" && sha256sum -c qualification.sha256)
echo "PASS: scanned and smoke-tested review image $image_id; candidate only, not deployed"
