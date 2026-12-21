"""CI-only qualification of two exact images sharing a disposable topology.

The n8n two-credential orchestration is a separate proof; these clients test
the actual status and review endpoints together without any live deployment.
"""
import json
import re
from hashlib import sha256
from pathlib import Path
from time import sleep

BRIDGE_IMAGE = "careerops-status-bridge:ci"
BRIDGE_SERVICE = "careerops-joint-status-ci"
BRIDGE_HOST = "careerops-n8n-bridge.internal"
BRIDGE_ROLE = "careerops_n8n_status_reader"
MEMBERS = {"image.tar", "image.tar.sha256", "image.id", "base.digest", "source.revision",
           "source.sha256", "apk-inventory.txt", "scanner.digest", "scanner.id",
           "scanner.version", "scan.json", "scan-metadata.txt"}
SOURCES = {"Dockerfile"} | {"careerops/" + name + ".py" for name in (
    "dashboard_activity", "dashboard_service", "dashboard_snapshot", "dashboard_web",
    "n8n_status_bridge", "status_http", "status_repository", "n8n_status_bridge_service")}
ID_PATTERN = r"[a-f0-9]{64}"


def manifest_entries(lines, names, require):
    require(len(lines) == len(names), "Unexpected proof manifest length")
    entries = {}
    for line in lines:
        require(re.fullmatch(r"[a-f0-9]{64}  [A-Za-z0-9_./-]+", line), "Malformed proof manifest")
        name = line[66:]
        require(name in names and name not in entries, "Unexpected proof manifest member")
        entries[name] = line[:64]
    require(set(entries) == names, "Incomplete proof manifest")
    return entries


def load_bridge(docker, run, require, revision):
    out = Path("bridge-image-artifact")
    require(out.is_dir() and not out.is_symlink() and
            {p.name for p in out.iterdir()} == MEMBERS | {"qualification.sha256"},
            "Unexpected bridge artifact inventory")
    require(all(p.is_file() and not p.is_symlink() for p in out.iterdir()), "Invalid bridge proof file")
    manifest_entries((out / "qualification.sha256").read_text().splitlines(), MEMBERS, require)
    run("verify bridge proof", "sha256sum", "-c", "qualification.sha256", cwd=out)
    manifest_entries((out / "image.tar.sha256").read_text().splitlines(), {"image.tar"}, require)
    run("verify bridge archive", "sha256sum", "-c", "image.tar.sha256", cwd=out)
    require((out / "source.revision").read_text().strip() == revision, "Bridge revision mismatch")
    sources = manifest_entries((out / "source.sha256").read_text().splitlines(), SOURCES, require)
    for name, digest in sources.items():
        path = Path("infra/status-bridge/Dockerfile" if name == "Dockerfile" else name)
        require(sha256(path.read_bytes()).hexdigest() == digest, "Bridge source mismatch")
    image_id = (out / "image.id").read_text().strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", image_id), "Invalid bridge image identity")
    docker("load exact bridge archive", "image", "load", "--input", str(out / "image.tar"))
    require(docker("inspect exact bridge image", "image", "inspect", "--format", "{{.Id}}",
                   BRIDGE_IMAGE).stdout.strip() == image_id, "Bridge image mismatch")
    return image_id


STATUS_PROBE = r'''import http.client,json,os,ssl,sys
from pathlib import Path
sys.path.insert(0,"/opt/careerops")
from careerops.n8n_status_bridge_service import no_default_route
def require(ok):
    if not ok: raise ValueError("Invalid status proof")
def main():
    ipv6=Path("/proc/net/ipv6_route")
    require(os.geteuid()==10001 and os.getegid()==10001 and os.statvfs("/").f_flag & os.ST_RDONLY)
    flags=dict(line.split(":",1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    require(flags.get("NoNewPrivs","").strip()=="1" and int(flags["CapEff"].strip(),16)==0)
    require(no_default_route(Path("/proc/net/route").read_text(),ipv6.read_text() if ipv6.is_file() else ""))
    request=json.load(sys.stdin)
    require(set(request)=={"token","status","body"})
    context=ssl.create_default_context(cafile="/fixture/ca.crt")
    c=http.client.HTTPSConnection("careerops-n8n-bridge.internal",8443,context=context,timeout=10)
    try:
        try: c.connect()
        except ssl.SSLCertVerificationError:
            require(request["status"] is None)
            return
        require(request["status"] is not None)
        c.request("GET","/v1/simulation-status",headers={"Authorization":"Bearer "+request["token"]})
        r=c.getresponse()
        require(r.status==request["status"] and r.getheader("Cache-Control")=="no-store" and
                r.getheader("Content-Type")=="application/json" and r.getheader("Transfer-Encoding") is None)
        raw=r.read(4097)
        require(len(raw)<=4096 and r.getheader("Content-Length")==str(len(raw)))
        def unique(pairs):
            value={}
            for k,v in pairs:
                require(k not in value)
                value[k]=v
            return value
        require(json.dumps(json.loads(raw,object_pairs_hook=unique),sort_keys=True)==json.dumps(request["body"],sort_keys=True))
    finally: c.close()
try:
    main()
    print("PASS_STATUS_PEER")
except Exception:
    sys.exit(1)
'''


def status_peer(docker, require, limits, app_network, topology, ca, token, status, body):
    result = docker("joint status HTTPS peer", "run", "--rm", *limits, "--network", app_network,
                    "--add-host", f"{BRIDGE_HOST}:{topology.bridge_app}",
                    "--mount", f"type=bind,source={ca},target=/fixture/ca.crt,readonly",
                    "--entrypoint", "/usr/bin/python3", "-i", BRIDGE_IMAGE, "-I", "-B", "-c",
                    STATUS_PROBE, data=json.dumps(dict(token=token, status=status, body=body)), check=False)
    require(result.returncode == 0 and result.stdout.splitlines() == ["PASS_STATUS_PEER"],
            "Joint status response mismatch")



CROSS_ROLE_PROBE = r'''import json,sys
from pathlib import Path
import psycopg2
sys.path.insert(0,"/opt/careerops")
from careerops.dashboard_service import DB_HOST
from careerops.n8n_status_bridge import BRIDGE_ROLE
def main():
    if sys.argv[1]=="fromreview":
        directory=Path("/run/careerops-review/runtime")
        role=BRIDGE_ROLE
    elif sys.argv[1]=="frombridge":
        directory=Path("/run/careerops-bridge")
        role="careerops_review_reader"
    else: raise ValueError("Invalid fixture")
    cfg=json.loads((directory/"network.json").read_text())
    try:
        conn=psycopg2.connect(host=DB_HOST,hostaddr=cfg["database"],port=5432,dbname="careerops",
                              user=role,password=sys.stdin.read(),sslmode="verify-full",
                              sslrootcert=str(directory/"postgres-ca.pem"),connect_timeout=5,gssencmode="disable")
    except psycopg2.OperationalError as exc:
        if "pg_hba.conf rejects connection" not in str(exc):
            raise ValueError("Expected HBA denial")
    else:
        conn.close()
        raise ValueError("Unexpected cross-source connection")
try:
    main()
    print("PASS_CROSS_ROLE_HBA")
except Exception:
    sys.exit(1)
'''


def cross_role_denials(docker, require, review_container, bridge_container, review_password, bridge_password):
    for container, mode, password in ((review_container, "fromreview", bridge_password),
                                      (bridge_container, "frombridge", review_password)):
        result = docker("joint cross-source ACL", "exec", "-i", container, "/usr/bin/python3", "-I", "-B",
                        "-c", CROSS_ROLE_PROBE, mode, data=password, check=False)
        require(result.returncode == 0 and result.stdout.splitlines() == ["PASS_CROSS_ROLE_HBA"],
                "Joint cross-source HBA denial not proven")
    print("PASS: both correct SQL credentials rejected from the other service source", flush=True)


def start_bridge(docker, run, require, stack, root, topology, app_network, db_network,
                 limits, certificate, db_ca, password, token, image_id, review_container, pg):
    require(docker("bridge preflight", "container", "inspect", BRIDGE_SERVICE, check=False).returncode != 0,
            "Existing bridge fixture")
    require(docker("bridge image identity", "image", "inspect", "--format", "{{.Id}}",
                   BRIDGE_IMAGE).stdout.strip() == image_id, "Bridge image changed")
    ca, cert, key = certificate(root, "bridge", BRIDGE_HOST)
    directory = root / "bridge-runtime"
    directory.mkdir(mode=0o700)
    files = {"network.json": json.dumps({"app": topology.bridge_app, "database": topology.pg,
                                       "database_source": topology.bridge_db}).encode(),
             "postgres-password": password.encode(), "http-token": token.encode(),
             "postgres-ca.pem": db_ca.read_bytes(), "https-cert.pem": cert.read_bytes(),
             "https-key.pem": key.read_bytes()}
    for name, raw in files.items():
        path = directory / name
        path.write_bytes(raw)
        path.chmod(0o400)
    run("bridge mount owner", "sudo", "chown", "-R", "10001:10001", str(directory))
    run("bridge mount mode", "sudo", "chmod", "500", str(directory))
    container = docker("start exact bridge candidate", "run", "-d", "--name", BRIDGE_SERVICE, *limits,
                       "--network", f"name={db_network},ip={topology.bridge_db}",
                       "--network", f"name={app_network},ip={topology.bridge_app}",
                       "--mount", f"type=bind,source={directory},target=/run/careerops-bridge,readonly",
                       BRIDGE_IMAGE).stdout.strip()
    require(re.fullmatch(ID_PATTERN, container), "Invalid bridge container")
    stack.callback(docker, "remove bridge fixture", "rm", "-f", container)
    info = json.loads(docker("inspect bridge candidate", "inspect", container).stdout)[0]
    require(info["Image"] == image_id and not any((info["NetworkSettings"].get("Ports") or {}).values())
            and set(info["NetworkSettings"]["Networks"]) == {app_network, db_network},
            "Unexpected bridge identity, network or published port")
    for network, expected in ((app_network, {container, review_container}), (db_network, {container, review_container, pg})):
        info = json.loads(docker("inspect joint network", "network", "inspect", network).stdout)[0]
        require(info["Internal"] and set(info.get("Containers") or {}) == expected, "Unexpected joint peer inventory")
    for _ in range(20):
        if "CareerOps isolated HTTPS reader listening" in docker("bridge readiness", "logs", container).stdout.splitlines():
            break
        require(docker("bridge runtime state", "inspect", "--format", "{{.State.Running}}", container).stdout.strip() == "true",
                "Bridge stopped")
        sleep(1)
    else:
        raise ValueError("Bridge startup not proven")
    return ca, container


def joint_scenarios(require, set_controls, status, fingerprint, status_call, review_call,
                    bridge_token, review_token, bridge_ca, review_ca, expected_review):
    require(bridge_token != review_token, "Shared HTTP credential")
    def check(stop, limit, sent, review_status, body):
        set_controls(stop, limit)
        before = fingerprint()
        snapshot = status()
        require(snapshot["mode"] == "simulation" and snapshot["emergency_stop"] is stop
                and snapshot["daily_limit"] == limit and snapshot["simulated_today"] == sent
                and snapshot["applications_sent"] == 0, "Unexpected synthetic joint state")
        status_call(bridge_ca, bridge_token, 200, snapshot)
        review_call(review_token, review_status, body)
        require(fingerprint() == before, "Joint peers modified business data")

    # The earlier #52 fixture reserved one synthetic slot. Increase only the
    # disposable quota to 2 to exercise open and stopped states independently.
    check(True, 2, 1, 409, {"error": "review_blocked"})
    before = fingerprint()
    status_call(bridge_ca, review_token, 401, {"error": "unauthorized"})
    status_call(review_ca, bridge_token, None, None)
    review_call(bridge_token, 401, {"error": "unauthorized"})
    require(fingerprint() == before, "Denied joint peer modified business data")
    check(False, 2, 1, 200, expected_review)
    check(False, 1, 1, 409, {"error": "review_blocked"})
    check(True, 1, 1, 409, {"error": "review_blocked"})
    print("PASS: joint exact status and review peers, independent credentials and CA, zero business writes or submissions", flush=True)
