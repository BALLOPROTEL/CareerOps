#!/usr/bin/env bash
# Real container guards, real read-only binds, real offline PDF/message.
# No SQL server or real source used in this smoke.
set -Eeuo pipefail
umask 077
[[ "${GITHUB_ACTIONS:-}" = true && "${RUNNER_OS:-}" = Linux ]]
[[ "$#" = 1 && "$1" = careerops-review:ci ]]
image=$1
root=$(mktemp -d)
app=careerops-review-ci-app
db=careerops-review-ci-db
app_id=
db_id=
cleanup() {
  local rc=$?
  trap - EXIT
  if [[ -n "$db_id" ]]; then docker network rm "$db_id" >/dev/null || rc=1; fi
  if [[ -n "$app_id" ]]; then docker network rm "$app_id" >/dev/null || rc=1; fi
  sudo rm -rf -- "$root" || rc=1
  exit "$rc"
}
trap cleanup EXIT
for n in "$app" "$db"; do
  if docker network inspect "$n" >/dev/null 2>&1; then exit 1; fi
done
app_id=$(docker network create --internal --subnet 172.30.242.0/28 --label careerops.review-ci=synthetic "$app")
db_id=$(docker network create --internal --subnet 172.30.243.0/28 --label careerops.review-ci=synthetic "$db")
for n in "$app_id" "$db_id"; do
  [[ "$(docker network inspect "$n" --format '{{.Internal}}')" = true ]]
  [[ "$(docker network inspect "$n" --format '{{len .Containers}}')" = 0 ]]
done
mkdir "$root/runtime" "$root/input" "$root/approval"
python3 - "$root" <<'PY'
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

root=Path(sys.argv[1])
now=datetime.now(timezone.utc).replace(microsecond=0)
stamp=now.strftime("%Y-%m-%dT%H:%M:%SZ")
source="greenhouse:global:fictional-ci"
def write(path, value):
    raw=json.dumps(value, allow_nan=False).encode()
    (root/path).write_bytes(raw)
    return raw
write("runtime/network.json", {"app":"172.30.242.2","database":"172.30.243.3",
      "database_source":"172.30.243.2","tenant_id":"00000000-0000-4000-8000-000000000011"})
for name in ("postgres-ca.pem","https-cert.pem","https-key.pem"):
    # No key or CA material: neither TLS nor SQL is contacted in this test.
    (root/"runtime"/name).write_bytes(b"synthetic-not-a-cert")
(root/"runtime/postgres-password").write_bytes(b"fixture_postgres_public_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
(root/"runtime/http-token").write_bytes(b"fixture_https_public_bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")
catalog=write("input/catalog.json", {"version":1,"sources":[{
    "provider":"greenhouse","slug":"fictional-ci","employer":"Fictional employer",
    "region":"global","allowed_hosts":["boards.greenhouse.io"],
    "careers_url":"https://example.invalid/careers","board_url":"https://boards.greenhouse.io/fictional-ci",
    "verified_on":now.date().isoformat(),"enabled":True}]})
snapshot=write("input/snapshot.json", {"version":1,"source":source,"observed_at":stamp,
    "payload":{"jobs":[{"id":123,"title":"Junior DevOps","absolute_url":"https://boards.greenhouse.io/fictional-ci/jobs/123",
        "content":"<p>Linux Docker</p>","location":{"name":"Paris"}}]}})
write("approval/approval.json", {"version":1,"source":source,"approved":True,
    "egress_qualified":True,"catalog_sha256":sha256(catalog).hexdigest(),
    "snapshot_sha256":sha256(snapshot).hexdigest(),"approved_at":stamp})
PY
chmod 400 "$root"/{runtime,input,approval}/*
sudo chown -R 10002:10002 "$root"/{runtime,input,approval}
sudo chmod 500 "$root"/{runtime,input,approval}
limits=(--rm --pull never --cap-drop ALL --security-opt no-new-privileges
        --memory 256m --memory-swap 256m --cpus 1 --pids-limit 32 --ulimit core=0:0)
net=(--network "name=$app,ip=172.30.242.2" --network "name=$db,ip=172.30.243.2")
mounts=(--mount "type=bind,source=$root/runtime,target=/run/careerops-review/runtime,readonly"
        --mount "type=bind,source=$root/input,target=/run/careerops-review/input,readonly"
        --mount "type=bind,source=$root/approval,target=/run/careerops-review/approval,readonly")
# Independent stdin fixture, never part of the build context or written in container.
docker run -i "${limits[@]}" --read-only "${net[@]}" "${mounts[@]}" \
  --entrypoint /usr/bin/python3 "$image" -I -B -c '
import sys
sys.path.insert(0,"/opt/careerops")
from datetime import datetime, timezone
from hashlib import sha256
import json, re
from careerops import review_runtime as rt
from careerops.cv_bundle import compose_draft
rt.runtime_guard()
data=rt.read_inputs()
config=rt.network_config(data["network.json"])
rt.local_network(config)
snap=rt.admit_operator_snapshot(data["catalog.json"],data["snapshot.json"],data["approval.json"],now=datetime.now(timezone.utc))
offers=snap.offers_at(datetime.now(timezone.utc))
assert len(offers)==1
print("PASS: real non-root RO runtime, zero caps, no default route, three exact mounts, local source and fixture admission")
document=json.load(sys.stdin)
assert document["name"]=="Camille Exemple" and document["approved"] is True
class FixtureRepository:
    tenant_id=config["tenant_id"]
    def simulation_status(self):
        return {"mode":"simulation","quota_day":datetime.now(timezone.utc).date().isoformat(),
                "emergency_stop":False,"daily_limit":10,"simulated_today":0,"applications_sent":0}
    def approved_profile(self):
        return {"version":1,"data":{"target_roles":["DevOps"],"skills":["Linux"],"availability":"2027-09-01"}}
    def _scalar(self, statement, params):
        assert statement=="SELECT careerops.approved_cv_document(%s::uuid)" and params==(self.tenant_id,)
        return document
bundle=compose_draft(FixtureRepository(),offers[0])
assert bundle.pdf.startswith(b"%PDF-") and len(re.findall(rb"/Type\s*/Page\b",bundle.pdf))==1
assert bundle.pdf.count(b"/FontFile2")>=2 and b"/ToUnicode" in bundle.pdf
assert bundle.cv_sha256==sha256(bundle.pdf).hexdigest()
assert bundle.message_sha256==sha256((bundle.message.subject+"\n"+bundle.message.body).encode()).hexdigest()
assert bundle.requires_review and bundle.applications_sent==0 and bundle.selected_fact_ids
assert compose_draft(FixtureRepository(),offers[0]).pdf==bundle.pdf
print("PASS: real deterministic one-page PDF with embedded Unicode fonts, review-only message, no file output")
' < fixtures/cv.synthetic.json

# Test actual guard rejection, not just generic startup failures.
guard='import sys; sys.path.insert(0,"/opt/careerops"); from careerops import review_runtime as rt
try: rt.runtime_guard()
except ValueError: print("PASS: runtime guard refused")
else: raise SystemExit(1)'
for option in root writable env; do
  extra=(--read-only)
  case "$option" in
    root) extra+=(--user 0:0);;
    writable) extra=();;
    env) extra+=(--env PGHOST=fixture.invalid);;
  esac
  docker run "${limits[@]}" "${extra[@]}" --network none --entrypoint /usr/bin/python3 "$image" -I -B -c "$guard"
done
# Hold the input set and network namespace constant. Positive controls in
# the same network-none setup must pass; each negative changes one property.
mount_guard='import os,stat,sys
sys.path.insert(0,"/opt/careerops")
from careerops import review_runtime as rt
case=sys.argv[1]
assert case in ("valid","writable-approval","shared-token")
rt.runtime_guard()
# Independent observation of the exact fixture and mount state before
# the real guard: do not count a missing input as a writable-mount refusal.
assert set(os.listdir(rt.ROOT))==set(rt.FILES)
assert os.statvfs(rt.ROOT).f_flag & os.ST_RDONLY
for name,members in rt.FILES.items():
    directory=rt.ROOT/name
    assert set(os.listdir(directory))==set(members)
    assert bool(os.statvfs(directory).f_flag & os.ST_RDONLY)==(case!="writable-approval" or name!="approval")
    info=directory.stat()
    assert stat.S_ISDIR(info.st_mode) and not directory.is_symlink()
    assert (info.st_uid,info.st_gid,stat.S_IMODE(info.st_mode))==(rt.UID,rt.GID,0o500)
    for filename,limit in members.items():
        path=directory/filename
        info=path.stat()
        assert stat.S_ISREG(info.st_mode) and not path.is_symlink() and info.st_nlink==1
        assert (info.st_uid,info.st_gid)==(rt.UID,rt.GID) and 0<info.st_size<=limit
        expected=0o440 if case=="shared-token" and name=="runtime" and filename=="http-token" else 0o400
        assert stat.S_IMODE(info.st_mode)==expected
        assert bool(os.statvfs(path).f_flag & os.ST_RDONLY)==(case!="writable-approval" or name!="approval")
if case=="valid":
    assert set(rt.read_inputs())=={f for members in rt.FILES.values() for f in members}
    print("PASS: positive mount control, all three exact inputs RO")
else:
    try: rt.read_inputs()
    except ValueError: print("PASS: mount/file guard refused "+case)
    else: raise SystemExit(1)'
mount_test() {
  local case=$1
  shift
  docker run "${limits[@]}" --read-only --network none "$@" \
    --entrypoint /usr/bin/python3 "$image" -I -B -c "$mount_guard" "$case"
}
mount_test valid "${mounts[@]}"
# The array contains option/value pairs: preserve runtime AND input here.
mount_test writable-approval "${mounts[@]:0:4}" \
  --mount "type=bind,source=$root/approval,target=/run/careerops-review/approval"
sudo chmod 440 "$root/runtime/http-token"
mount_test shared-token "${mounts[@]}"
sudo chmod 400 "$root/runtime/http-token"
mount_test valid "${mounts[@]}"

# Explicitly unapproved snapshot: the same inputs and actual entrypoint must
# refuse before network or SQL, with the single sanitized startup line.
sudo python3 - "$root/approval/approval.json" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
a=json.loads(p.read_bytes())
a["approved"]=False
p.write_text(json.dumps(a))
PY
docker run "${limits[@]}" --read-only --network none "${mounts[@]}" \
  --entrypoint /usr/bin/python3 "$image" -I -B -c '
import sys
sys.path.insert(0,"/opt/careerops")
from careerops import review_runtime as rt
try: rt.run()
except PermissionError as exc:
    assert str(exc)=="Source approval or egress qualification absent"
    print("PASS: actual runtime admission denied before network/SQL")
else: raise SystemExit(1)'
rc=0
docker run "${limits[@]}" --read-only --network none "${mounts[@]}" "$image" > "$root/refusal.log" 2>&1 || rc=$?
[[ "$rc" = 1 && "$(cat "$root/refusal.log")" = 'CareerOps isolated HTTPS composition refused startup' ]]
for n in "$app_id" "$db_id"; do
  [[ "$(docker network inspect "$n" --format '{{len .Containers}}')" = 0 ]]
done
echo 'PASS: actual image entrypoint fail-closed, no SQL/TLS connection, no published port'
