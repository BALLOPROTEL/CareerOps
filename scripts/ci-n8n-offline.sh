#!/usr/bin/env bash
# Disposable CI ONLY. No host credentials, volumes, or network in the test containers.
set -euo pipefail
umask 077
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/fixtures"
python3 scripts/n8n-ci-fixtures.py "$work/fixtures"
# Only synthetic JSON must be readable by the image's non-root user.
chmod 755 "$work/fixtures"
chmod 644 "$work/fixtures/"*.json
image=$(sed -n 's/^    image: \(docker\.n8n\.io\/n8nio\/n8n:[^ ]*@sha256:[a-f0-9]\{64\}\)$/\1/p' compose.yaml)
[[ "$image" =~ @sha256:[a-f0-9]{64}$ ]]
docker pull "$image"
for case in allowed stopped quota live malformed sent; do
  # The fixture directory is mounted read-only and no real DB or project is connected.
  set +e
  docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
    -e N8N_DIAGNOSTICS_ENABLED=false -e N8N_VERSION_NOTIFICATIONS_ENABLED=false \
    -e N8N_TEMPLATES_ENABLED=false -e N8N_COMMUNITY_PACKAGES_ENABLED=false \
    -e N8N_BLOCK_ENV_ACCESS_IN_NODE=true -e N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES=true \
    -e 'NODES_EXCLUDE=["n8n-nodes-base.executeCommand","n8n-nodes-base.localFileTrigger","n8n-nodes-base.readWriteFile","n8n-nodes-base.code"]' \
    -v "$work/fixtures:/fixtures:ro" --entrypoint sh "$image" -ec \
    'n8n import:workflow --input="/fixtures/$1.json" && n8n execute --id="careeropsci$1"' sh "$case" \
    >"$work/$case.log" 2>&1
  rc=$?
  set -e
  if [[ "$case" == allowed ]]; then
    [[ "$rc" == 0 ]] && grep -q 'REVIEW_ONLY' "$work/$case.log" && ! grep -q 'CAREEROPS_GATE_BLOCKED' "$work/$case.log" || { cat "$work/$case.log"; exit 1; }
  else
    [[ "$rc" != 0 ]] && grep -q 'CAREEROPS_GATE_BLOCKED' "$work/$case.log" || { cat "$work/$case.log"; exit 1; }
  fi
  echo "PASS: n8n fixture $case"
done
