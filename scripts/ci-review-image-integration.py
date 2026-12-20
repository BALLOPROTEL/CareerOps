"""Draft CI-only exact image -> HTTPS -> PostgreSQL qualification.

No live host, credentials, data, external source or deployment. Run only on
a fresh GitHub-hosted CI runner after the candidate image proof succeeds.
"""
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import subprocess
from tempfile import TemporaryDirectory
from time import sleep

PROJECT = "careerops-j02-ci"
DB_NET = "careerops-review-int-db"
APP_NET = "careerops-review-int-app"
PG_IP = "172.30.244.2"
REVIEW_DB_IP = "172.30.244.14"
REVIEW_APP_IP = "172.30.245.14"
DB_HOST = "careerops-postgres.internal"
REVIEW_HOST = "careerops-review.internal"
ROLE = "careerops_review_reader"
TENANT = "00000000-0000-4000-8000-000000000011"
IMAGE = "careerops-review:ci"
SERVICE = "careerops-review-integration"
EXPECTED = {"result": "REVIEW_ONLY", "offers": 4, "drafts": 1, "review": 1,
            "duplicate": 1, "deferred": 1, "reservations_created": 0, "applications_sent": 0}
LIMITS = ["--pull", "never", "--read-only", "--cap-drop", "ALL",
          "--security-opt", "no-new-privileges", "--memory", "256m",
          "--memory-swap", "256m", "--cpus", "1", "--pids-limit", "32", "--ulimit", "core=0:0"]
DC = ["docker", "compose", "-p", PROJECT]


class FixtureFailure(RuntimeError):
    """Failure label generated only by the synthetic test harness."""


def require(condition, label):
    if not condition:
        raise FixtureFailure(label)


def run(label, *args, data=None, check=True, timeout=180, cwd=None):
    """Never include generated secret/SQL/workflow or raw stderr in errors."""
    try:
        result = subprocess.run(args, input=data, capture_output=True, text=True,
                                timeout=timeout, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired):
        raise FixtureFailure(label + ": process unavailable or timed out") from None
    if check and result.returncode:
        raise FixtureFailure(f"{label}: exit {result.returncode}")
    return result


def docker(label, *args, **kwargs):
    return run(label, "docker", *args, **kwargs)


def compose(label, *args, **kwargs):
    return run(label, *DC, *args, **kwargs)


def sql(label, statement):
    return compose(label, "exec", "-T", "postgres", "psql", "-X", "-qAt",
                   "-v", "ON_ERROR_STOP=1", "-U", "postgres", "-d", "careerops",
                   data=statement).stdout.strip()


def provision(script, variable):
    return compose("provision " + script, "exec", "-T", "postgres", "psql", "-X", "-qAt",
                   "-v", "ON_ERROR_STOP=1", "-v", f"{variable}={TENANT}",
                   "-U", "postgres", "-d", "careerops",
                   data=Path("scripts", script).read_text())


def q(value):
    return "'" + str(value).replace("'", "''") + "'"


def controls(stop):
    sql("synthetic controls", f"SELECT careerops.set_controls('{TENANT}',{str(stop).lower()},1);")


def fingerprint():
    names = ("schema_migrations", "tenants", "profiles", "offers", "offer_sources", "applications",
             "reservations", "audit", "offer_observations", "cv_documents", "cv_artifacts", "simulation_ledger")
    return tuple(sql("business fingerprint", f"SELECT encode(sha256(convert_to(coalesce(string_agg(to_jsonb(t)::text,"
                     f" ',' ORDER BY to_jsonb(t)::text),''),'UTF8')),'hex') FROM careerops.{name} t;") for name in names)


def seed():
    sql("seed tenant", f"INSERT INTO careerops.tenants(id) VALUES ('{TENANT}');")
    profile = json.dumps({"target_roles": ["DevOps"], "skills": ["Linux"], "availability": "2027-09-01"})
    require(sql("put profile", f"SET ROLE careerops_runtime; SELECT careerops.put_profile('{TENANT}',{q(profile)}::jsonb);") == "1", "profile")
    sql("approve profile", f"SELECT careerops.approve_profile('{TENANT}',1);")
    doc = json.loads(Path("fixtures/cv.synthetic.json").read_text())
    doc.update(approved=False, name="PRIVATE-CONTACT-FIXTURE")
    require(sql("put document", f"SELECT careerops.put_cv_document('{TENANT}',{q(json.dumps(doc))}::jsonb);") == "1", "document")
    sql("approve document", f"SELECT careerops.approve_cv_document('{TENANT}',1);")
    controls(True)
    provision("provision-status-reader.sql", "status_tenant")
    provision("provision-dashboard-activity.sql", "status_tenant")
    provision("provision-n8n-status-reader.sql", "status_tenant")
    provision("provision-review-reader.sql", "review_tenant")
    require(sql("review disabled", f"SELECT count(*) FROM pg_authid WHERE rolname='{ROLE}' AND NOT rolcanlogin AND rolpassword IS NULL;") == "1", "NOLOGIN")


def certificate(root, name, hostname):
    ca, ca_key = root / (name + "-ca.crt"), root / (name + "-ca.key")
    cert, key, csr = (root / (name + suffix) for suffix in (".crt", ".key", ".csr"))
    ext = root / (name + ".ext")
    ext.write_text(f"subjectAltName=DNS:{hostname}\nbasicConstraints=critical,CA:FALSE\n"
                   "keyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n"
                   "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n")
    def openssl(*args):
        return run("fixture certificate", "openssl", *map(str, args), timeout=30)
    openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
            "-subj", "/CN=CareerOps synthetic " + name, "-keyout", ca_key, "-out", ca,
            "-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign",
            "-addext", "subjectKeyIdentifier=hash")
    openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", f"/CN={hostname}",
            "-keyout", key, "-out", csr)
    openssl("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key, "-CAcreateserial",
            "-days", "1", "-extfile", ext, "-out", cert)
    openssl("verify", "-x509_strict", "-purpose", "sslserver", "-verify_hostname", hostname,
            "-CAfile", ca, cert)
    ca.chmod(0o644)
    return ca, cert, key


def postgres_tls(cert, key, password):
    for source, target in ((cert, "/tmp/review-ci-server.crt"), (key, "/tmp/review-ci-server.key")):
        compose("copy synthetic cert", "cp", str(source), "postgres:" + target)
        compose("owner synthetic cert", "exec", "-T", "-u", "root", "postgres", "chown", "postgres:postgres", target)
        compose("mode synthetic cert", "exec", "-T", "-u", "root", "postgres", "chmod", "600", target)
    for statement in (
        "ALTER SYSTEM SET ssl_cert_file = '/tmp/review-ci-server.crt';",
        "ALTER SYSTEM SET ssl_key_file = '/tmp/review-ci-server.key';",
        "ALTER SYSTEM SET ssl = on;",
        "SELECT pg_reload_conf();",
    ):
        sql("enable synthetic TLS", statement)
    for _ in range(20):
        if sql("check TLS", "SHOW ssl;") == "on":
            break
        sleep(1)
    else:
        raise FixtureFailure("TLS not ready before HBA")
    rules = (f"local all {ROLE} reject\nlocal replication {ROLE} reject\n"
             f"hostssl careerops {ROLE} {REVIEW_DB_IP}/32 scram-sha-256\n"
             f"host replication all 172.30.244.0/28 reject\n"
             f"host all all 172.30.244.0/28 reject\n"
             f"host replication {ROLE} 0.0.0.0/0 reject\n"
             f"host replication {ROLE} ::/0 reject\n"
             f"host all {ROLE} 0.0.0.0/0 reject\n"
             f"host all {ROLE} ::/0 reject\n")
    compose("prepend synthetic HBA", "exec", "-T", "-u", "postgres", "postgres", "sh", "-ec",
            'umask 077; { cat; cat "$PGDATA/pg_hba.conf"; } > "$PGDATA/pg_hba.conf.review-ci"; '
            'mv "$PGDATA/pg_hba.conf.review-ci" "$PGDATA/pg_hba.conf"', data=rules)
    require(sql("validate HBA", "SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL;") == "0", "HBA invalid")
    sql("reload HBA", "SELECT pg_reload_conf();")
    sql("enable synthetic LOGIN", f"BEGIN; SET LOCAL password_encryption='scram-sha-256'; ALTER ROLE {ROLE} LOGIN PASSWORD {q(password)}; COMMIT;")
    require(sql("SCRAM", f"SELECT count(*) FROM pg_authid WHERE rolname='{ROLE}' AND rolcanlogin AND rolpassword LIKE 'SCRAM-SHA-256%';") == "1", "SCRAM")


def input_mounts(root, password, token, db_ca, review_cert, review_key):
    for name in ("runtime", "input", "approval"):
        (root / name).mkdir(mode=0o700)
    def write(path, value):
        raw = json.dumps(value, allow_nan=False).encode()
        (root / path).write_bytes(raw)
        return raw
    write("runtime/network.json", {"app": REVIEW_APP_IP, "database": PG_IP,
          "database_source": REVIEW_DB_IP, "tenant_id": TENANT})
    for name, value in (("postgres-password", password.encode()), ("http-token", token.encode()),
                        ("postgres-ca.pem", db_ca.read_bytes()), ("https-cert.pem", review_cert.read_bytes()),
                        ("https-key.pem", review_key.read_bytes())):
        (root / "runtime" / name).write_bytes(value)
    now = datetime.now(timezone.utc).replace(microsecond=0)
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    source = "greenhouse:global:fictional-ci"
    catalog = write("input/catalog.json", {"version": 1, "sources": [{
        "provider": "greenhouse", "slug": "fictional-ci", "employer": "Fictional employer", "region": "global",
        "allowed_hosts": ["boards.greenhouse.io"], "careers_url": "https://example.invalid/careers",
        "board_url": "https://boards.greenhouse.io/fictional-ci", "verified_on": now.date().isoformat(), "enabled": True}]})
    jobs = [{"id": i, "title": title, "absolute_url": f"https://boards.greenhouse.io/fictional-ci/jobs/{i}",
             "content": "<p>Linux Docker Kubernetes CI/CD</p>", "location": {"name": "Paris"},
             "requisition_id": ref} for i, title, ref in ((1, "DevOps junior", "REVIEW-1"),
                   (4, "DevOps junior", "REVIEW-1"), (2, "Cloud junior", "REVIEW-2"), (3, "Senior DevOps", "REVIEW-3"))]
    snapshot = write("input/snapshot.json", {"version": 1, "source": source, "observed_at": stamp, "payload": {"jobs": jobs}})
    write("approval/approval.json", {"version": 1, "source": source,
          "catalog_sha256": sha256(catalog).hexdigest(), "snapshot_sha256": sha256(snapshot).hexdigest(),
          "approved_at": stamp, "approved": True, "egress_qualified": True})
    mounts = []
    for name in ("runtime", "input", "approval"):
        directory = root / name
        for file in directory.iterdir():
            file.chmod(0o400)
        run("mount owner", "sudo", "chown", "-R", "10002:10002", str(directory))
        run("mount mode", "sudo", "chmod", "500", str(directory))
        mounts += ["--mount", f"type=bind,source={directory},target=/run/careerops-review/{name},readonly"]
    return mounts


CLIENT = r"""
import http.client,json,ssl,sys
sys.path.insert(0,"/opt/careerops")
from careerops.n8n_status_bridge_service import no_default_route
from pathlib import Path
p=Path("/proc/net/ipv6_route")
assert no_default_route(Path("/proc/net/route").read_text(), p.read_text() if p.exists() else "")
x=json.load(sys.stdin)
ctx=ssl.create_default_context(cafile="/fixture/ca.crt")
c=http.client.HTTPSConnection(x["host"],8444,context=ctx,timeout=10)
try:
    c.request(x["method"],x["path"],body=x["body"],headers={"Authorization":"Bearer "+x["token"]})
    r=c.getresponse()
    result=json.loads(r.read(4096))
    assert r.getheader("Cache-Control")=="no-store" and r.status==x["status"] and result==x["result"]
    assert x["status"] is not None
except ssl.SSLCertVerificationError:
    assert x["status"] is None
finally:
    c.close()
print("PASS: verified client expectation")
"""


def peer(ca, token, status, result, *, method="POST", host=REVIEW_HOST, body=None, path="/v1/review-batch"):
    request = dict(host=host, method=method, token=token, status=status, result=result, body=body, path=path)
    return docker("HTTPS peer", "run", "--rm", *LIMITS, "--network", APP_NET,
                  "--add-host", f"{host}:{REVIEW_APP_IP}",
                  "--mount", f"type=bind,source={ca},target=/fixture/ca.crt,readonly",
                  "--entrypoint", "/usr/bin/python3", "-i", IMAGE, "-I", "-B", "-c", CLIENT,
                  data=json.dumps(request))


SQL_PROBE = r"""
import sys
sys.path.insert(0,"/opt/careerops")
from careerops import review_runtime as rt
from careerops.review_repository import review_connection_factory,make_review_scope,REVIEW_ROLE
import psycopg2
rt.runtime_guard()
data=rt.read_inputs()
config=rt.network_config(data["network.json"])
password=rt._token(data["postgres-password"])
ca=rt.ROOT/"runtime/postgres-ca.pem"
factory=review_connection_factory(config["database"],ca,password)
scope=make_review_scope(factory,config["tenant_id"],expected_source=config["database_source"])
with scope() as repository:
    assert repository.simulation_status()["emergency_stop"] is True
    assert repository.approved_profile()["version"]==1
    assert repository._scalar("SELECT careerops.approved_cv_document(%s::uuid)",(config["tenant_id"],))["name"]=="PRIVATE-CONTACT-FIXTURE"
from careerops.dashboard_service import DB_HOST
args=dict(host=DB_HOST,hostaddr=config["database"],port=5432,dbname="careerops",user=REVIEW_ROLE,password=password,
          connect_timeout=5,sslmode="verify-full",sslrootcert=str(ca),gssencmode="disable")
for override in ({"sslmode":"disable"},{"host":"wrong.internal"},{"sslrootcert":str(rt.ROOT/"runtime/https-cert.pem")},{"dbname":"postgres"},{"dbname":"n8n"},{"password":"wrong"}):
    try: c=psycopg2.connect(**{**args,**override})
    except psycopg2.OperationalError: pass
    else:
        c.close()
        raise AssertionError("Unexpected SQL access")
for override in ({"user":"postgres"},{"user":"careerops_runtime"},{"user":"careerops_status_reader"},
                 {"replication":"true","dbname":"replication"}):
    try:
        c=psycopg2.connect(**{**args,**override})
    except psycopg2.OperationalError as exc:
        assert "pg_hba.conf rejects connection" in str(exc)
    else:
        c.close()
        raise AssertionError("Unexpected HBA access")
for statement in ("SELECT * FROM careerops.cv_documents","SELECT * FROM careerops.profiles",
                  "SELECT * FROM careerops.simulation_ledger","SELECT careerops.operator_dashboard_activity()",
                  "SET ROLE careerops_runtime","CREATE TABLE careerops.unauthorized(id integer)"):
    c=psycopg2.connect(**args,options="-c default_transaction_read_only=off")
    try:
        with c.cursor() as cur:
            cur.execute("SELECT ssl,host(inet_client_addr()) FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
            assert cur.fetchone()==(True,config["database_source"])
            try: cur.execute(statement)
            except psycopg2.errors.InsufficientPrivilege: pass
            else: raise AssertionError("Unexpected SQL privilege")
    finally:
        c.rollback()
        c.close()
print("PASS: actual TLS SQL source and ACL denials")
"""


def fill_synthetic_quota():
    # Only the test harness submits a simulated reservation in its isolated DB.
    # No review endpoint writes are authorized.
    from uuid import uuid4
    from careerops.domain import offer_key
    title, employer, ref = "DevOps fixture quota", "Fictional employer", "quota-fixture"
    key = offer_key(TENANT, employer, title, ref)
    values = (TENANT, key, employer, title, ref, "fixture", ref)
    offer = int(sql("synthetic quota offer", "SET ROLE careerops_runtime; SELECT careerops.ingest_offer("
                    + ",".join(map(q, values)) + ");"))
    application = int(sql("synthetic quota application", f"SET ROLE careerops_runtime; "
                          f"SELECT careerops.prepare_application('{TENANT}',{offer},1,'portal');"))
    require(sql("synthetic quota reservation", f"SET ROLE careerops_runtime; "
                f"SELECT careerops.reserve_simulation('{TENANT}',{application},'{uuid4()}');") == "simulated",
            "Fixture quota reservation")
    status = json.loads(sql("synthetic quota status", f"SELECT careerops.simulation_status('{TENANT}');"))
    require(status["simulated_today"] == status["daily_limit"] == 1 and status["applications_sent"] == 0,
            "Fixture quota exhausted")


def main():
    # Entry point is deliberately fixed and CI-only. No payload from caller.
    require(os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_OS") == "Linux",
            "Disposable GitHub CI only")
    import re
    revision = os.environ.get("GITHUB_SHA", "")
    require(re.fullmatch(r"[a-f0-9]{40}", revision), "Invalid revision")
    require(not Path(".env").exists() and not Path(".env").is_symlink(), "Existing environment")
    for kind in ("ps", "volume", "network"):
        args = ["ps", "-aq"] if kind == "ps" else [kind, "ls", "-q"]
        require(not docker("project preflight", *args, "--filter", f"label=com.docker.compose.project={PROJECT}").stdout.strip(), "Existing CI project")
    for name in (DB_NET, APP_NET):
        require(docker("network preflight", "network", "inspect", name, check=False).returncode != 0, "Existing network")
    require(docker("service preflight", "container", "inspect", SERVICE, check=False).returncode != 0, "Existing service")
    out = Path("review-image-artifact")
    require((out / "source.revision").read_text().strip() == revision, "Mismatched source revision")
    members = {"image.tar", "image.tar.sha256", "image.id", "base.digest", "source.revision",
               "source.sha256", "apk-inventory.txt", "scanner.digest", "scanner.id",
               "scanner.version", "scan.json", "scan-metadata.txt"}
    manifest = (out / "qualification.sha256").read_text().splitlines()
    require(len(manifest) == len(members) and all(re.fullmatch(r"[a-f0-9]{64}  [a-z0-9.-]+", line) for line in manifest)
            and {line[66:] for line in manifest} == members, "Unexpected evidence manifest")
    require(all((out / name).is_file() and not (out / name).is_symlink() for name in members),
            "Unexpected evidence file")
    run("verify image proof", "sha256sum", "-c", "qualification.sha256", cwd=out)
    # Reject unexpected paths before verifying the source inventory.
    sources = (out / "source.sha256").read_text().splitlines()
    require(bool(sources) and all(re.fullmatch(r"[a-f0-9]{64}  [A-Za-z0-9_./-]+", line)
                and not Path(line[66:]).is_absolute() and ".." not in Path(line[66:]).parts
                for line in sources), "Unexpected source manifest")
    for line in sources:
        name = line[66:]
        require(name == "Dockerfile" or re.fullmatch(r"careerops/[a-z_0-9]+\.py", name),
                "Unexpected source member")
        target = Path("infra/review-runtime/Dockerfile" if name == "Dockerfile" else name)
        require(sha256(target.read_bytes()).hexdigest() == line[:64], "Source file mismatch")
    expected_image = (out / "image.id").read_text().strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", expected_image), "Image identity")
    docker("load exact archive", "image", "load", "--input", str(out / "image.tar"))
    require(docker("inspect exact image", "image", "inspect", "--format", "{{.Id}}", IMAGE).stdout.strip() == expected_image, "Image mismatch")
    with ExitStack() as stack:
        root = Path(stack.enter_context(TemporaryDirectory()))
        stack.callback(run, "remove fixture tree", "sudo", "rm", "-rf", "--", str(root))
        run("generate disposable env", "python3", "scripts/init-env.py")
        stack.callback(Path(".env").unlink)
        stack.callback(compose, "destroy synthetic DB", "down", "-v", "--remove-orphans")
        compose("build synthetic postgres", "build", "--pull", "postgres", timeout=300)
        compose("start synthetic postgres", "up", "-d", "--no-build", "--pull", "never", "--wait", "postgres", timeout=240)
        run("provision synthetic DB", "bash", "scripts/provision-business.sh", PROJECT)
        sql("migration 002", "SET ROLE careerops_owner;\n" + Path("migrations/002_offer_observations.sql").read_text())
        run("migrations 003/004", "bash", "scripts/apply-j04-j05.sh", PROJECT)
        seed()
        password, token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        db_ca, db_cert, db_key = certificate(root, "postgres", DB_HOST)
        app_ca, app_cert, app_key = certificate(root, "review", REVIEW_HOST)
        # SQL identity is ephemeral; disable it again even before destroying the clone.
        stack.callback(sql, "neutralize synthetic role", f"ALTER ROLE {ROLE} NOLOGIN PASSWORD NULL;")
        postgres_tls(db_cert, db_key, password)
        pg = compose("postgres identity", "ps", "-q", "postgres").stdout.strip()
        require(re.fullmatch(r"[a-f0-9]{64}", pg), "Invalid postgres container")
        for name, subnet in ((DB_NET, "172.30.244.0/28"), (APP_NET, "172.30.245.0/28")):
            network = docker("create private network", "network", "create", "--internal", "--subnet", subnet,
                             "--label", "careerops.review-ci=synthetic", name).stdout.strip()
            require(re.fullmatch(r"[a-f0-9]{64}", network), "Invalid network ID")
            stack.callback(docker, "remove private network", "network", "rm", network)
            require(docker("inspect private network", "network", "inspect", "--format", "{{.Internal}}", network).stdout.strip()=="true", "Network not internal")
        docker("attach synthetic postgres", "network", "connect", "--ip", PG_IP, DB_NET, pg)
        stack.callback(docker, "detach synthetic postgres", "network", "disconnect", DB_NET, pg)
        mounts = input_mounts(root, password, token, db_ca, app_cert, app_key)
        container = docker("start candidate", "run", "-d", "--name", SERVICE, *LIMITS,
                           "--network", f"name={DB_NET},ip={REVIEW_DB_IP}",
                           "--network", f"name={APP_NET},ip={REVIEW_APP_IP}",
                           *mounts, IMAGE).stdout.strip()
        require(re.fullmatch(r"[a-f0-9]{64}", container), "Invalid runtime container")
        stack.callback(docker, "remove candidate", "rm", "-f", container)
        info = json.loads(docker("inspect candidate", "inspect", container).stdout)[0]
        require(not any((info["NetworkSettings"].get("Ports") or {}).values()) and
                set(info["NetworkSettings"]["Networks"]) == {DB_NET, APP_NET}, "Runtime network or publication")
        for _ in range(20):
            if "CareerOps isolated HTTPS composition listening" in docker("read startup", "logs", container).stdout.splitlines():
                break
            require(docker("runtime state", "inspect", "--format", "{{.State.Running}}", container).stdout.strip()=="true", "Runtime stopped")
            sleep(1)
        else:
            raise FixtureFailure("Runtime did not start")
        denied_listener = """
import socket,sys
try:
    with socket.create_connection((sys.argv[1],8444),timeout=3):
        raise SystemExit(1)
except (ConnectionRefusedError,TimeoutError):
    print("PASS: no accessible HTTPS listener on database interface")
"""
        docker("database interface listener denied", "run", "--rm", *LIMITS, "--network", DB_NET,
               "--entrypoint", "/usr/bin/python3", IMAGE, "-I", "-B", "-c", denied_listener, REVIEW_DB_IP)
        other_client = """
import psycopg2,sys
x=sys.stdin.read()
try:
    c=psycopg2.connect(host="careerops-postgres.internal",hostaddr=sys.argv[1],
        dbname="careerops",user="careerops_review_reader",password=x,sslmode="verify-full",
        sslrootcert="/fixture/ca.crt",connect_timeout=5,gssencmode="disable")
except psycopg2.OperationalError as exc:
    assert "pg_hba.conf rejects connection" in str(exc)
    print("PASS: verified alternate source explicitly rejected by HBA")
else:
    c.close()
    raise SystemExit(1)
"""
        docker("other database source denied", "run", "--rm", *LIMITS, "--network", DB_NET,
               "--mount", f"type=bind,source={db_ca},target=/fixture/ca.crt,readonly",
               "--entrypoint", "/usr/bin/python3", "-i", IMAGE, "-I", "-B", "-c", other_client,
               PG_IP, data=password)
        initial = fingerprint()
        docker("actual SQL transport", "exec", container, "/usr/bin/python3", "-I", "-B", "-c", SQL_PROBE)
        peer(app_ca, token, 409, {"error":"review_blocked"})
        peer(app_ca, "wrong", 401, {"error":"unauthorized"})
        peer(app_ca, token, 405, {"error":"method_not_allowed"}, method="GET")
        peer(app_ca, token, 400, {"error":"invalid_request"}, body="x")
        peer(app_ca, token, None, None, host="wrong.internal")
        peer(db_ca, token, None, None)
        require(fingerprint()==initial, "Denied requests modified business rows")
        print("PASS: exact archived image -> TLS PostgreSQL, actual ACL and HTTPS refusals; stopped; no business writes", flush=True)
        controls(False)
        stack.callback(controls, True)
        before = fingerprint()
        peer(app_ca, token, 200, EXPECTED)
        require(fingerprint()==before, "Review mutated business rows")
        print("PASS: actual image returned exact review aggregate, no business writes", flush=True)
        fill_synthetic_quota()
        before = fingerprint()
        peer(app_ca, token, 409, {"error":"review_blocked"})
        require(fingerprint()==before, "Quota denial mutated business rows")
        print("PASS: synthetic quota exhausted, independent review HTTP denied", flush=True)
        controls(True)
        before = fingerprint()
        peer(app_ca, token, 409, {"error":"review_blocked"})
        require(fingerprint()==before, "Stop request mutated business rows")
        status = json.loads(sql("final status", f"SELECT careerops.simulation_status('{TENANT}');"))
        require(status["mode"] == "simulation" and status["emergency_stop"] is True
                and status["simulated_today"] == 1 and status["applications_sent"] == 0,
                "Unexpected final status")
        print("PASS: synthetic stop restored, zero submissions", flush=True)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main()
    except FixtureFailure as exc:
        print("REFUS: image integration qualification: " + str(exc), flush=True)
        raise SystemExit(1) from None
    except Exception as exc:
        print("REFUS: image integration qualification (" + type(exc).__name__ + ")", flush=True)
        raise SystemExit(1) from None
