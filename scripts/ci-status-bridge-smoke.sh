#!/usr/bin/env bash
# Wire-level smoke of the real container runtime, no business database.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" = true && "${RUNNER_OS:-}" = Linux ]]
[[ "$#" = 1 && "$1" = careerops-status-bridge:ci ]]
image=$1
root=$(mktemp -d)
app=careerops-bridge-ci-app
db=careerops-bridge-ci-db
peer=careerops-bridge-ci-peer
label=careerops.bridge-ci=synthetic
app_created=0
db_created=0
peer_created=0
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ "$peer_created" = 1 ]]; then
    if [[ "$(docker inspect --format '{{index .Config.Labels "careerops.bridge-ci"}}' "$peer")" = synthetic ]]; then
      docker rm -f "$peer" >/dev/null || rc=1
    else rc=1; fi
  fi
  if [[ "$app_created" = 1 ]]; then docker network rm "$app" >/dev/null || rc=1; fi
  if [[ "$db_created" = 1 ]]; then docker network rm "$db" >/dev/null || rc=1; fi
  sudo rm -rf -- "$root"
  exit "$rc"
}
trap cleanup EXIT
for n in "$app" "$db"; do
  if docker network inspect "$n" >/dev/null 2>&1; then exit 1; fi
done
if docker inspect "$peer" >/dev/null 2>&1; then exit 1; fi
docker network create --internal --subnet 172.30.240.0/28 --label "$label" "$app"
app_created=1
docker network create --internal --subnet 172.30.241.0/28 --label "$label" "$db"
db_created=1
mkdir "$root/cred"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=CI synthetic bridge CA' -keyout "$root/ca.key" -out "$root/ca.crt" -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign,cRLSign -addext subjectKeyIdentifier=hash >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=careerops-n8n-bridge.internal' -keyout "$root/cred/https-key.pem" -out "$root/server.csr" >/dev/null 2>&1
printf '%s\n' 'subjectAltName=DNS:careerops-n8n-bridge.internal' 'basicConstraints=critical,CA:FALSE' 'keyUsage=critical,digitalSignature,keyEncipherment' 'extendedKeyUsage=serverAuth' 'subjectKeyIdentifier=hash' 'authorityKeyIdentifier=keyid,issuer' > "$root/ext"
openssl x509 -req -in "$root/server.csr" -CA "$root/ca.crt" -CAkey "$root/ca.key" -CAcreateserial -days 1 -extfile "$root/ext" -out "$root/cred/https-cert.pem" >/dev/null 2>&1
openssl verify -x509_strict -purpose sslserver -verify_hostname careerops-n8n-bridge.internal -CAfile "$root/ca.crt" "$root/cred/https-cert.pem"
cp "$root/ca.crt" "$root/cred/postgres-ca.pem"
# Public synthetic strings and an unused DB address; never any live credentials.
printf '%s' 'fixture_postgres_public_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa' > "$root/cred/postgres-password"
printf '%s' 'fixture_https_public_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb' > "$root/cred/http-token"
printf '%s' '{"app":"172.30.240.2","database":"172.30.241.3","database_source":"172.30.241.2"}' > "$root/cred/network.json"
chmod 444 "$root/ca.crt"
chmod 400 "$root/cred/"*
sudo chown -R 10001:10001 "$root/cred"
sudo chmod 500 "$root/cred"
docker run -d --name "$peer" --label "$label" --pull never \
  --network "name=$app,ip=172.30.240.2,alias=careerops-n8n-bridge.internal" \
  --network "name=$db,ip=172.30.241.2" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 128m --pids-limit 32 \
  --mount "type=bind,source=$root/cred,target=/run/careerops-bridge,readonly" "$image"
peer_created=1
docker inspect "$peer" --format '{{json .NetworkSettings.Ports}}' | python3 -c 'import sys,json; assert not any((json.load(sys.stdin) or {}).values())'
[[ "$(docker network inspect "$app" --format '{{.Internal}}')" = true ]]
[[ "$(docker network inspect "$db" --format '{{.Internal}}')" = true ]]
ready=0
for _ in $(seq 1 30); do
  if docker logs "$peer" 2>&1 | grep -Fxq 'CareerOps isolated HTTPS reader listening'; then ready=1; break; fi
  [[ "$(docker inspect "$peer" --format '{{.State.Running}}')" = true ]]
  sleep 1
done
[[ "$ready" = 1 ]]
# Independent client on app network: authenticates TLS, rejects writes, fails
# closed if the dedicated PostgreSQL destination is not available.
docker run --rm --pull never --network "$app" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 128m --pids-limit 32 \
  --mount "type=bind,source=$root/ca.crt,target=/tmp/ca.crt,readonly" \
  --entrypoint /usr/bin/python3 "$image" -I -B -c '
import http.client,json,ssl
context=ssl.create_default_context(cafile="/tmp/ca.crt")
host="careerops-n8n-bridge.internal"
for method,token,expected in [("GET","wrong",401),("POST","fixture_https_public_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",405),("GET","fixture_https_public_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",503)]:
 c=http.client.HTTPSConnection(host,8443,context=context,timeout=15)
 try:
  c.request(method,"/v1/simulation-status",headers={"Authorization":"Bearer "+token})
  r=c.getresponse()
  assert r.status==expected and r.getheader("Cache-Control")=="no-store"
  assert set(json.loads(r.read(4096)))=={"error"}
 finally: c.close()
print("PASS: verified peer TLS, HTTP 401/405/503, unavailable DB fails closed")
'
# A client attached only to database network cannot use the app listener.
docker run --rm --pull never --network "$db" --read-only --cap-drop ALL \
  --security-opt no-new-privileges --entrypoint /usr/bin/python3 "$image" -I -B -c '
import socket
try:
 s=socket.create_connection(("172.30.241.2",8443),timeout=3)
except OSError: print("PASS: HTTPS not listening on database interface")
else:
 s.close()
 raise SystemExit(1)
'
echo 'PASS: non-root sidecar runtime with two isolated networks and read-only mounts'
