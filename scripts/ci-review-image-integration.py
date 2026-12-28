"""Draft CI-only exact image -> HTTPS -> PostgreSQL qualification.

No live host, credentials, data, external source or deployment. Run only on
a fresh GitHub-hosted CI runner after the candidate image proof succeeds.
"""
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from ipaddress import ip_address, ip_network
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import re
import subprocess
from tempfile import TemporaryDirectory
from time import sleep

from ci_review_n8n_fixture import image_prepare, qualify
from ci_joint_bridge_fixture import BRIDGE_ROLE, load_bridge, start_bridge, status_peer, joint_scenarios, cross_role_denials
from ci_joint_n8n_fixture import native_joint_scenarios, run_joint_fixture
from ci_joint_load_fixture import qualify_load

PROJECT = "careerops-j02-ci"
DB_NET = "careerops-review-int-db"
APP_NET = "careerops-review-int-app"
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


def controls(stop, limit=1):
    require(type(stop) is bool and type(limit) is int and limit in (1, 2), "Invalid fixture controls")
    sql("synthetic controls", f"SELECT careerops.set_controls('{TENANT}',{str(stop).lower()},{limit});")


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
    require(sql("bridge disabled", f"SELECT count(*) FROM pg_authid WHERE rolname='{BRIDGE_ROLE}' AND NOT rolcanlogin AND rolpassword IS NULL;") == "1", "Bridge NOLOGIN")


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


def postgres_tls(cert, key, password, bridge_password, topology):
    # The TLS key is never copied into a publicly writable directory.
    data_dir = Path(sql("verify database data directory", "SHOW data_directory;"))
    require(data_dir == Path("/var/lib/postgresql/data"), "Unexpected synthetic PGDATA")
    tls_dir = data_dir / "review-ci-tls"
    compose("create private cert directory", "exec", "-T", "-u", "postgres", "postgres",
            "mkdir", "-m", "700", str(tls_dir))
    for source, filename in ((cert, "server.crt"), (key, "server.key")):
        target = str(tls_dir / filename)
        compose("copy synthetic cert", "cp", str(source), "postgres:" + target)
        compose("owner synthetic cert", "exec", "-T", "-u", "root", "postgres", "chown", "postgres:postgres", target)
        compose("mode synthetic cert", "exec", "-T", "-u", "root", "postgres", "chmod", "600", target)
    for statement in (
        "ALTER SYSTEM SET ssl_cert_file = 'review-ci-tls/server.crt';",
        "ALTER SYSTEM SET ssl_key_file = 'review-ci-tls/server.key';",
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
             f"local all {BRIDGE_ROLE} reject\nlocal replication {BRIDGE_ROLE} reject\n"
             f"hostssl careerops {ROLE} {topology.review_db}/32 scram-sha-256\n"
             f"hostssl careerops {BRIDGE_ROLE} {topology.bridge_db}/32 scram-sha-256\n"
             f"host replication all {topology.db_subnet} reject\n"
             f"host all all {topology.db_subnet} reject\n"
             f"host replication {ROLE} 0.0.0.0/0 reject\n"
             f"host replication {ROLE} ::/0 reject\n"
             f"host all {ROLE} 0.0.0.0/0 reject\n"
             f"host all {ROLE} ::/0 reject\n"
             f"host replication {BRIDGE_ROLE} 0.0.0.0/0 reject\n"
             f"host replication {BRIDGE_ROLE} ::/0 reject\n"
             f"host all {BRIDGE_ROLE} 0.0.0.0/0 reject\n"
             f"host all {BRIDGE_ROLE} ::/0 reject\n")
    compose("prepend synthetic HBA", "exec", "-T", "-u", "postgres", "postgres", "sh", "-ec",
            'umask 077; { cat; cat "$PGDATA/pg_hba.conf"; } > "$PGDATA/pg_hba.conf.review-ci"; '
            'mv "$PGDATA/pg_hba.conf.review-ci" "$PGDATA/pg_hba.conf"', data=rules)
    require(sql("validate HBA", "SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL;") == "0", "HBA invalid")
    sql("reload HBA", "SELECT pg_reload_conf();")
    sql("enable synthetic LOGIN", f"BEGIN; SET LOCAL password_encryption='scram-sha-256'; ALTER ROLE {ROLE} LOGIN PASSWORD {q(password)}; COMMIT;")
    require(sql("SCRAM", f"SELECT count(*) FROM pg_authid WHERE rolname='{ROLE}' AND rolcanlogin AND rolpassword LIKE 'SCRAM-SHA-256%';") == "1", "SCRAM")
    # Independent ephemeral user and source; no grant or runtime role change.
    require(bridge_password != password, "Shared database credential")
    sql("enable synthetic bridge LOGIN", f"BEGIN; SET LOCAL password_encryption='scram-sha-256'; ALTER ROLE {BRIDGE_ROLE} LOGIN PASSWORD {q(bridge_password)}; COMMIT;")
    require(sql("bridge SCRAM", f"SELECT count(*) FROM pg_authid WHERE rolname='{BRIDGE_ROLE}' AND rolcanlogin AND rolpassword LIKE 'SCRAM-SHA-256%';") == "1", "Bridge SCRAM")


def input_mounts(root, password, token, db_ca, review_cert, review_key, topology):
    for name in ("runtime", "input", "approval"):
        (root / name).mkdir(mode=0o700)
    def write(path, value):
        raw = json.dumps(value, allow_nan=False).encode()
        (root / path).write_bytes(raw)
        return raw
    write("runtime/network.json", {"app": topology.review_app, "database": topology.pg,
          "database_source": topology.review_db, "tenant_id": TENANT})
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


@dataclass(frozen=True)
class Topology:
    db_subnet: str
    pg: str
    review_db: str
    review_app: str
    bridge_db: str
    bridge_app: str


def inspect_private_network(identifier, name):
    from careerops.dashboard_service import private_ipv4
    raw = json.loads(docker("inspect private network", "network", "inspect", identifier).stdout)
    require(len(raw) == 1, "Unexpected network inventory")
    info = raw[0]
    require(info["Id"] == identifier and info["Name"] == name and info["Internal"]
            and info["Driver"] == "bridge" and not info["EnableIPv6"]
            and not info.get("Containers")
            and info["Labels"].get("careerops.review-ci") == "synthetic", "Unexpected network topology")
    configs = info["IPAM"]["Config"]
    require(len(configs) == 1, "Unexpected network IPAM")
    config = configs[0]
    subnet = ip_network(config["Subnet"])
    gateway = ip_address(config["Gateway"])
    require(subnet.version == 4 and subnet.prefixlen <= 28
            and private_ipv4(subnet.network_address) and private_ipv4(subnet.broadcast_address)
            and gateway in subnet, "Unexpected private network range")
    return subnet, gateway


def isolated_network(stack, name):
    # Ask Docker IPAM for a non-overlapping private range. Recreate it explicitly
    # because Docker requires a user-configured subnet for fixed fixture IPs.
    # The disposable runner is exclusive; a conflicting allocation fails closed.
    options = ("network", "create", "--internal", "--label", "careerops.review-ci=synthetic")
    identifier = docker("allocate fixture range", *options, name).stdout.strip()
    require(re.fullmatch(r"[a-f0-9]{64}", identifier), "Invalid allocation ID")
    try:
        subnet, gateway = inspect_private_network(identifier, name)
    finally:
        docker("release fixture allocation", "network", "rm", identifier)
    identifier = docker("create private network", *options, "--subnet", str(subnet),
                        "--gateway", str(gateway), name).stdout.strip()
    require(re.fullmatch(r"[a-f0-9]{64}", identifier), "Invalid network ID")
    stack.callback(docker, "remove private network", "network", "rm", identifier)
    require(inspect_private_network(identifier, name) == (subnet, gateway), "Unexpected explicit allocation")
    addresses = [addr for addr in (subnet[i] for i in range(2, 15))
                 if addr != gateway and addr != subnet.broadcast_address]
    require(len(addresses) >= 3, "Insufficient fixture addresses")
    return subnet, addresses


def create_topology(stack):
    db, db_addresses = isolated_network(stack, DB_NET)
    app, app_addresses = isolated_network(stack, APP_NET)
    require(not db.overlaps(app), "Overlapping networks")
    return Topology(str(db), str(db_addresses[0]), str(db_addresses[-1]), str(app_addresses[-1]),
                    str(db_addresses[-2]), str(app_addresses[-2]))


def probe(label, mode, *args, data=None):
    result = docker(label, *args, data=data, check=False)
    if result.returncode:
        # Only a bounded, structured fixture stage and class, never stderr/trace.
        markers = [line for line in result.stdout.splitlines()
                   if re.fullmatch(r"REFUS_PROBE:[a-z-]+:[A-Za-z]+", line)]
        detail = markers[-1] if len(markers) == 1 else "no probe marker"
        raise FixtureFailure(label + ": " + detail)
    require(result.stdout.splitlines() == ["PASS_PROBE:" + mode], label + ": invalid proof")


def peer(case, topology, ca, token, status, result, *, method="POST", host=REVIEW_HOST, body=None, path="/v1/review-batch"):
    request = dict(host=host, method=method, token=token, status=status, result=result, body=body, path=path)
    probe("HTTPS peer " + case, "https", "run", "--rm", *LIMITS, "--network", APP_NET,
          "--add-host", f"{host}:{topology.review_app}",
          "--mount", f"type=bind,source={ca},target=/fixture/ca.crt,readonly",
          "--entrypoint", "/usr/bin/python3", "-i", IMAGE, "-I", "-B", "-c",
          Path("scripts/ci-review-image-probes.py").read_text(), "https", data=json.dumps(request))
    print("PASS: HTTPS peer " + case, flush=True)


def fill_synthetic_quota():
    # Only the test harness submits a simulated reservation in its isolated DB.
    # No review endpoint writes are authorized.
    from uuid import uuid4
    from careerops.domain import offer_key
    title, employer, ref = "devops fixture quota", "fictional employer", "quota-fixture"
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
    # Verify the exact runtime build inventory, including the two review tools.
    expected_sources = {"Dockerfile", "scripts/mvp_review_dashboard.py", "scripts/review_archive.py"}
    expected_sources.update("careerops/" + name + ".py" for name in (
        "review_runtime review_repository review_policy review_sources review_service "
        "review_http review_batch batch cv_bundle cv_document cv_editorial cv_facts "
        "cv_message cv_pdf cv_store discovery domain persistence registry "
        "dashboard_activity dashboard_service dashboard_snapshot dashboard_web "
        "n8n_status_bridge status_http status_repository n8n_status_bridge_service "
        "lever_public smartrecruiters_public portal_feed portal_vault review_portal portal_runtime "
    ).split())
    require(len(sources) == len(expected_sources)
            and {line[66:] for line in sources} == expected_sources,
            "Unexpected or incomplete source inventory")
    for line in sources:
        name = line[66:]
        target = Path("infra/review-runtime/Dockerfile" if name == "Dockerfile" else name)
        require(target.is_file() and not target.is_symlink()
                and sha256(target.read_bytes()).hexdigest() == line[:64], "Source file mismatch")
    expected_image = (out / "image.id").read_text().strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}", expected_image), "Image identity")
    docker("load exact archive", "image", "load", "--input", str(out / "image.tar"))
    require(docker("inspect exact image", "image", "inspect", "--format", "{{.Id}}", IMAGE).stdout.strip() == expected_image, "Image mismatch")
    bridge_id = load_bridge(docker, run, require, revision)
    n8n_id = image_prepare(docker, require)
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
        bridge_password, bridge_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        require(len({password, token, bridge_password, bridge_token}) == 4, "Shared synthetic credential")
        db_ca, db_cert, db_key = certificate(root, "postgres", DB_HOST)
        app_ca, app_cert, app_key = certificate(root, "review", REVIEW_HOST)
        # SQL identity is ephemeral; disable it again even before destroying the clone.
        stack.callback(sql, "neutralize synthetic role", f"ALTER ROLE {ROLE} NOLOGIN PASSWORD NULL;")
        stack.callback(sql, "neutralize synthetic bridge role", f"ALTER ROLE {BRIDGE_ROLE} NOLOGIN PASSWORD NULL;")
        topology = create_topology(stack)
        postgres_tls(db_cert, db_key, password, bridge_password, topology)
        pg = compose("postgres identity", "ps", "-q", "postgres").stdout.strip()
        require(re.fullmatch(r"[a-f0-9]{64}", pg), "Invalid postgres container")
        docker("attach synthetic postgres", "network", "connect", "--ip", topology.pg, DB_NET, pg)
        stack.callback(docker, "detach synthetic postgres", "network", "disconnect", DB_NET, pg)
        mounts = input_mounts(root, password, token, db_ca, app_cert, app_key, topology)
        container = docker("start candidate", "run", "-d", "--name", SERVICE, *LIMITS,
                           "--network", f"name={DB_NET},ip={topology.review_db}",
                           "--network", f"name={APP_NET},ip={topology.review_app}",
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
        probe_code = Path("scripts/ci-review-image-probes.py").read_text()
        probe("database interface listener denied", "listener", "run", "--rm", *LIMITS, "--network", DB_NET,
              "--add-host", f"careerops-review-db.internal:{topology.review_db}",
              "--entrypoint", "/usr/bin/python3", IMAGE, "-I", "-B", "-c", probe_code, "listener")
        probe("other database source denied", "alternate", "run", "--rm", *LIMITS, "--network", DB_NET,
              "--add-host", f"{DB_HOST}:{topology.pg}",
              "--mount", f"type=bind,source={db_ca},target=/fixture/ca.crt,readonly",
              "--entrypoint", "/usr/bin/python3", "-i", IMAGE, "-I", "-B", "-c", probe_code,
              "alternate", data=password)
        def native_n8n(case, status, expected):
            before = fingerprint()
            qualify(docker, require, case, root, APP_NET, topology.review_app, app_ca,
                    token, status, expected, n8n_id)
            require(fingerprint() == before, "n8n fixture mutated business rows")

        initial = fingerprint()
        probe("actual SQL transport", "sql", "exec", container, "/usr/bin/python3",
              "-I", "-B", "-c", probe_code, "sql")
        peer("stop-active", topology, app_ca, token, 409, {"error":"review_blocked"})
        peer("wrong-token", topology, app_ca, secrets.token_urlsafe(32), 401, {"error":"unauthorized"})
        peer("method-denied", topology, app_ca, token, 405, {"error":"method_not_allowed"}, method="GET")
        peer("nonzero-content-length", topology, app_ca, token, 400, {"error":"invalid_request"}, body="declared")
        peer("actual-body", topology, app_ca, token, 400, {"error":"invalid_request"}, body="x")
        peer("wrong-host", topology, app_ca, token, None, None, host="wrong.internal")
        peer("wrong-ca", topology, db_ca, token, None, None)
        native_n8n("stopped", 409, {"error": "review_blocked"})
        native_n8n("wrongtoken", 401, {"error": "unauthorized"})
        native_n8n("wronghost", 409, {"error": "review_blocked"})
        native_n8n("untrusted", 409, {"error": "review_blocked"})
        require(fingerprint()==initial, "Denied requests modified business rows")
        print("PASS: exact archived image -> TLS PostgreSQL, actual ACL and HTTPS refusals; stopped; no business writes", flush=True)
        controls(False)
        stack.callback(controls, True)
        before = fingerprint()
        peer("review-only", topology, app_ca, token, 200, EXPECTED)
        native_n8n("allowed", 200, EXPECTED)
        require(fingerprint()==before, "Review mutated business rows")
        print("PASS: actual image returned exact review aggregate, no business writes", flush=True)
        fill_synthetic_quota()
        before = fingerprint()
        peer("quota-exhausted", topology, app_ca, token, 409, {"error":"review_blocked"})
        native_n8n("quota", 409, {"error": "review_blocked"})
        require(fingerprint()==before, "Quota denial mutated business rows")
        print("PASS: synthetic quota exhausted, independent review HTTP denied", flush=True)
        controls(True)
        before = fingerprint()
        peer("stop-restored", topology, app_ca, token, 409, {"error":"review_blocked"})
        require(fingerprint()==before, "Stop request mutated business rows")
        status = json.loads(sql("final status", f"SELECT careerops.simulation_status('{TENANT}');"))
        require(status["mode"] == "simulation" and status["emergency_stop"] is True
                and status["simulated_today"] == 1 and status["applications_sent"] == 0,
                "Unexpected final status")
        print("PASS: synthetic stop restored, zero submissions", flush=True)
        # Preserve all earlier one-peer native n8n proofs. Only now introduce
        # the second exact image in the same disposable topology.
        bridge_ca, bridge_container = start_bridge(docker, run, require, stack, root, topology, APP_NET, DB_NET,
                                 LIMITS, certificate, db_ca, bridge_password, bridge_token,
                                 bridge_id, container, pg)
        before = fingerprint()
        cross_role_denials(docker, require, container, bridge_container, password, bridge_password)
        peer("joint-cross-ca", topology, bridge_ca, token, None, None)
        require(fingerprint() == before, "Joint SQL or TLS denial mutated business rows")
        def joint_status():
            return json.loads(sql("joint fixture status", f"SELECT careerops.simulation_status('{TENANT}');"))

        joint_scenarios(require, controls, joint_status, fingerprint,
                        lambda ca, auth, code, body: status_peer(docker, require, LIMITS, APP_NET,
                                                                topology, ca, auth, code, body),
                        lambda auth, code, body: peer("joint", topology, app_ca, auth, code, body),
                        bridge_token, token, bridge_ca, app_ca, EXPECTED)
        native_joint_scenarios(require, controls, joint_status, fingerprint,
                               lambda case, snapshot: run_joint_fixture(
                                   docker, require, case, root, APP_NET, topology.bridge_app,
                                   topology.review_app, {container, bridge_container}, bridge_ca,
                                   app_ca, bridge_token, token, n8n_id, snapshot, EXPECTED))
        qualify_load(docker, require, controls, joint_status, fingerprint, LIMITS, APP_NET,
                     topology, {container, bridge_container}, bridge_ca, app_ca, bridge_token,
                     token, expected_image)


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
