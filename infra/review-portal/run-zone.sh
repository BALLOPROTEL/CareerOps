#!/usr/bin/env bash
# Root-owned dedicated service: rehydrate the encrypted approved seed into a
# disposable PostgreSQL tmpfs on each boot. Persist only the encrypted vault.
# This does not install WireGuard or alter the production stack/firewall.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ "$EUID" = 0 && "$#" = 0 ]]
base=/opt/careerops-review
cfg=/etc/careerops-review
state=/var/lib/careerops-review
run=/run/careerops-review
for p in "$base" "$cfg" "$state" "$run"; do [[ -d "$p" && ! -L "$p" && "$(stat -c %u "$p")" = 0 ]]; done
for f in ready pg-image-id review-image-id origin; do [[ -f "$cfg/$f" && ! -L "$cfg/$f" && "$(stat -c %u:%a "$cfg/$f")" = 0:400 ]]; done
for f in business.age business-identity.key archive-identity.key operator-password; do [[ -f "$state/$f" && ! -L "$state/$f" && "$(stat -c %u:%a "$state/$f")" = 0:400 ]]; done
for f in vault requests feeds; do [[ -d "$state/$f" && ! -L "$state/$f" ]]; done
[[ "$(stat -c %u:%g:%a "$state/vault")" = 10002:10002:700 && "$(stat -c %u:%g:%a "$state/requests")" = 10002:10002:2750 && "$(stat -c %u:%g:%a "$state/feeds")" = 10003:10002:2750 ]]
read -r PG_IMAGE < "$cfg/pg-image-id"
read -r WEB_IMAGE < "$cfg/review-image-id"
read -r ORIGIN < "$cfg/origin"
[[ "$PG_IMAGE" =~ ^sha256:[0-9a-f]{64}$ && "$WEB_IMAGE" =~ ^sha256:[0-9a-f]{64}$ ]]
[[ "$ORIGIN" = http://127.0.0.1:8766 || "$ORIGIN" =~ ^https://10\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}:8443$ ]]
[[ "$(docker image inspect --format '{{.Id}}' "$PG_IMAGE")" = "$PG_IMAGE" && "$(docker image inspect --format '{{.Id}}' "$WEB_IMAGE")" = "$WEB_IMAGE" ]]
[[ "$(docker image inspect --format '{{.Config.User}}' "$WEB_IMAGE")" = 10002:10002 ]]
for x in age age-keygen docker openssl python3 nsenter ip setpriv; do command -v "$x" >/dev/null; done
[[ "$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)" -ge 1200000 ]]
pg_name=careerops-review-zone-db
web_name=careerops-review-zone-web
[[ -z "$(docker ps -aq --filter "name=^/$pg_name$")" && -z "$(docker ps -aq --filter "name=^/$web_name$")" ]]
pg=; web=; relay=; tenant=; opened=0; phase=bootstrap
cleanup() {
  rc=$?; trap - EXIT INT TERM ERR
  if [[ -n "$relay" ]]; then kill "$relay" 2>/dev/null || true; wait "$relay" 2>/dev/null || true; fi
  if [[ -n "$web" ]]; then docker rm -f "$web" >/dev/null || rc=1; fi
  if [[ "$opened" = 1 && -n "$pg" ]]; then
    sql "SELECT careerops.set_controls('$tenant',true,10);" >/dev/null || rc=1
  fi
  if [[ -n "$pg" ]]; then docker rm -f "$pg" >/dev/null || rc=1; fi
  rm -f -- "$run/socket/portal.sock"
  [[ "$rc" = 0 ]] || echo "CareerOps zone stopped/refused at $phase" >&2
  exit "$rc"
}
trap cleanup EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
trap 'echo "Refused at phase $phase line $LINENO" >&2' ERR
mkdir -m 700 "$run/root" "$run/runtime" "$run/socket"
# The SSH operator may traverse only the socket directory; other runtime data remains private.
operator_gid=$(id -g careerops)
[[ "$operator_gid" =~ ^[1-9][0-9]*$ ]]
chmod 711 "$run"
chown 10004:"$operator_gid" "$run/socket"; chmod 750 "$run/socket"
pg=$(docker run -d --pull never --name "$pg_name" --label careerops.zone=isolated-review --network none --restart no --log-driver none --memory 768m --memory-swap 768m --pids-limit 128 --shm-size 96m --security-opt no-new-privileges --tmpfs /var/lib/postgresql/data:rw,nosuid,nodev,size=384m -e POSTGRES_PASSWORD="$(openssl rand -hex 32)" "$PG_IMAGE")
[[ "$pg" =~ ^[0-9a-f]{64}$ ]]
pid=$(docker inspect "$pg" --format '{{.State.Pid}}')
[[ "$pid" =~ ^[1-9][0-9]+$ && "$(readlink "/proc/$pid/ns/net")" != "$(readlink /proc/self/ns/net)" ]]
nsenter -t "$pid" -n ip addr add 10.77.0.17/32 dev lo
isolation() {
  [[ "$(docker inspect "$pg" --format '{{.HostConfig.NetworkMode}}')" = none ]]
  nsenter -t "$pid" -n ip -j link show | python3 -I -c 'import json,sys; assert {x["ifname"] for x in json.load(sys.stdin)}=={"lo"}'
  if nsenter -t "$pid" -n ip route get 1.1.1.1 >/dev/null 2>&1; then return 1; fi
  if nsenter -t "$pid" -n ip -6 route get 2606:4700:4700::1111 >/dev/null 2>&1; then return 1; fi
  docker inspect "$pg" --format '{{json .NetworkSettings.Ports}}' | python3 -I -c 'import json,sys; assert not any((json.load(sys.stdin) or {}).values())'
  docker inspect "$pg" --format '{{json .Mounts}}' | python3 -I -c 'import json,sys; assert not any(x.get("Type") in ("volume","bind") for x in json.load(sys.stdin))'
}
isolation
for i in $(seq 1 60); do docker exec "$pg" pg_isready -h 127.0.0.1 -U postgres -d postgres >/dev/null 2>&1 && break; sleep 1; done
docker exec "$pg" pg_isready -h 127.0.0.1 -U postgres -d postgres >/dev/null
psql() { docker exec -i "$pg" psql -X -qAt -v ON_ERROR_STOP=1 -U postgres "$@"; }
sql() { psql -d careerops -c "$1"; }
phase=restore
psql -d postgres <<'SQL'
CREATE ROLE careerops_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE careerops_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE careerops_status_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE ROLE careerops_n8n_status_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE ROLE careerops_review_reader NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE DATABASE careerops OWNER careerops_owner;
REVOKE ALL ON DATABASE careerops FROM PUBLIC;
GRANT CONNECT ON DATABASE careerops TO careerops_runtime;
SQL
sql 'REVOKE CREATE ON SCHEMA public FROM PUBLIC;'
age -d -i "$state/business-identity.key" "$state/business.age" | docker exec -i "$pg" pg_restore -U postgres -d careerops --exit-on-error >/dev/null 2>&1
[[ "$(sql 'SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations;')" = '{1,2,3,4}' ]]
[[ "$(sql 'SELECT array_agg(version ORDER BY version)::text FROM careerops.cv_documents WHERE approved;')" = '{1,2,3}' ]]
[[ "$(sql 'SELECT count(*) FROM careerops.tenants;')" = 1 ]]
tenant=$(sql "SELECT id FROM careerops.tenants WHERE mode='simulation' AND emergency_stop AND NOT live_consent AND daily_limit=10;")
[[ "$tenant" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]]
[[ "$(sql "SELECT careerops.simulation_status('$tenant')->>'applications_sent';")" = 0 ]]
[[ "$(sql "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='careerops' AND p.proname IN ('operator_review_status','operator_review_profile','operator_review_document');")" = 0 ]]
sql 'DROP ROLE careerops_review_reader;'
psql -d careerops -v "review_tenant=$tenant" < "$base/scripts/provision-review-reader.sql" >/dev/null
phase=tls
w="$run/root"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj '/CN=CareerOps isolated database CA' -keyout "$w/ca.key" -out "$w/ca.crt" -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' -addext 'subjectKeyIdentifier=hash' >/dev/null 2>&1
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=careerops-postgres.internal' -keyout "$w/server.key" -out "$w/server.csr" >/dev/null 2>&1
cat > "$w/ext" <<'EXT'
subjectAltName=DNS:careerops-postgres.internal
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
EXT
openssl x509 -req -in "$w/server.csr" -CA "$w/ca.crt" -CAkey "$w/ca.key" -CAcreateserial -days 2 -extfile "$w/ext" -out "$w/server.crt" >/dev/null 2>&1
openssl verify -x509_strict -purpose sslserver -verify_hostname careerops-postgres.internal -CAfile "$w/ca.crt" "$w/server.crt" >/dev/null
cat > "$w/pg_hba.conf" <<'HBA'
local all postgres trust
local all all reject
hostssl careerops careerops_review_reader 10.77.0.17/32 scram-sha-256
host all all 0.0.0.0/0 reject
host all all ::0/0 reject
HBA
for f in server.crt server.key pg_hba.conf; do
  docker exec -i -u postgres "$pg" sh -eu -c 'umask 077; dst="/var/lib/postgresql/data/$1"; (set -C; cat > "$dst.new"); chmod 600 "$dst.new"; mv -f "$dst.new" "$dst"; test -s "$dst"' sh "$f" < "$w/$f"
  [[ "$(docker exec -u postgres "$pg" sha256sum "/var/lib/postgresql/data/$f" | cut -d ' ' -f1)" = "$(sha256sum "$w/$f" | cut -d ' ' -f1)" ]]
done
password=$(openssl rand -hex 32)
psql -d careerops <<SQL >/dev/null
SET password_encryption='scram-sha-256';
ALTER ROLE careerops_review_reader LOGIN PASSWORD '$password';
ALTER SYSTEM SET ssl='on';
ALTER SYSTEM SET ssl_cert_file='server.crt';
ALTER SYSTEM SET ssl_key_file='server.key';
SELECT pg_reload_conf();
SQL
for i in $(seq 1 20); do [[ "$(sql 'SHOW ssl;')" = on ]] && break; sleep 1; done
[[ "$(sql 'SHOW ssl;')" = on && "$(sql 'SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL;')" = 0 ]]
recipient=$(age-keygen -y "$state/archive-identity.key")
python3 -I - "$tenant" "$recipient" "$ORIGIN" "$run/runtime/config.json" <<'PY'
import json,sys
from pathlib import Path
Path(sys.argv[4]).write_text(json.dumps({'tenant':sys.argv[1],'collector_uid':10003,'recipient':sys.argv[2],'origin':sys.argv[3]}))
PY
printf '%s\n' "$password" > "$run/runtime/postgres-password"; unset password
install -m 400 "$state/operator-password" "$run/runtime/operator-password"
install -m 400 "$state/archive-identity.key" "$run/runtime/age-identity.key"
install -m 400 "$w/ca.crt" "$run/runtime/postgres-ca.pem"
chown 10002:10002 "$run/runtime" "$run/runtime/"*; chmod 500 "$run/runtime"; chmod 400 "$run/runtime/"*
rm -f -- "$w/ca.key" "$w/server.key" "$w/server.csr"
phase=portal
isolation
web=$(docker run -d --pull never --name "$web_name" --label careerops.zone=isolated-review --network "container:$pg" --restart no --log-driver none --read-only --cap-drop ALL --security-opt no-new-privileges --memory 384m --memory-swap 384m --pids-limit 32 --mount "type=bind,source=$run/runtime,target=/run/careerops-portal,readonly" --mount "type=bind,source=$state/feeds,target=/feeds,readonly" --mount "type=bind,source=$state/requests,target=/requests" --mount "type=bind,source=$state/vault,target=/vault" --entrypoint /usr/bin/python3 "$WEB_IMAGE" -I -B -c "import sys; sys.path.insert(0,'/opt/careerops'); from careerops.portal_runtime import main; main()")
[[ "$web" =~ ^[0-9a-f]{64}$ ]]
rp=$(docker inspect "$web" --format '{{.State.Pid}}')
[[ "$rp" =~ ^[1-9][0-9]+$ && "$(readlink "/proc/$rp/ns/net")" = "$(readlink "/proc/$pid/ns/net")" ]]
ready=0
for i in $(seq 1 30); do
  if nsenter -t "$pid" -n python3 -I - "$ORIGIN" <<'PY'
import http.client,sys
from urllib.parse import urlsplit
c=http.client.HTTPConnection('127.0.0.1',8766,timeout=2)
c.request('GET','/dashboard',headers={'Host':urlsplit(sys.argv[1]).netloc})
assert c.getresponse().status==401
PY
  then ready=1; break; fi
  sleep 1
done
[[ "$ready" = 1 ]]
isolation
opened=1
sql "SELECT careerops.set_controls('$tenant',false,10);" >/dev/null
# A bounded service inside the clone network namespace, non-root and Unix socket only.
nsenter -t "$pid" -n setpriv --reuid 10004 --regid "$operator_gid" --clear-groups --no-new-privs /usr/bin/python3 -I "$base/infra/review-portal/private-relay.py" "$run/socket/portal.sock" &
relay=$!
phase=serving
# Rotate the ephemeral DB TLS certificate on a daily restart rather than allow expiration.
end=$((SECONDS+82800))
while (( SECONDS < end )); do
  kill -0 "$relay"
  [[ "$(docker inspect "$pg" --format '{{.State.Running}}')" = true && "$(docker inspect "$web" --format '{{.State.Running}}')" = true ]]
  sleep 10
done
# Nonzero exit triggers controlled recreation; no plaintext business data persisted.
exit 75
