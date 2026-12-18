"""Actual n8n -> HTTP -> PostgreSQL status proof in disposable CI only.

The HTTP server and all generated credentials/workflows are temporary fixtures.
The API has no write route, and the n8n container receives no DB credential or
Docker socket. This is not a deployment recipe.
"""
from base64 import b64encode
from http.client import HTTPConnection
from http.server import HTTPServer
from ipaddress import ip_address
import json
import os
from pathlib import Path
import runpy
import secrets
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from uuid import uuid4

from test_postgres import db, quote, controls, ingest, prepare, reserve
from careerops.status_http import make_status_handler
from careerops.dashboard_web import make_dashboard_handler
from careerops.status_repository import make_read_only_scope, STATUS_ROLE

T = "00000000-0000-4000-8000-000000000011"


def docker(*args, timeout=180, check=True):
    return subprocess.run(["docker", *args], text=True, capture_output=True,
                          timeout=timeout, check=check)


@unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") == "true"
                     and os.environ.get("COMPOSE_PROJECT_NAME") == "careerops-j02-ci",
                     "Disposable CI only")
class N8nStatusBridgeTests(unittest.TestCase):
    def test_real_n8n_reads_real_sql_controls(self):
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{T}')")
        payload = json.dumps({"target_roles": ["DevOps"], "skills": ["Linux"],
                              "availability": "2027-09-01"})
        self.assertEqual(db(f"SELECT careerops.put_profile('{T}',{quote(payload)}::jsonb)", runtime=True), "1")
        db(f"SELECT careerops.approve_profile('{T}',1)")
        self.addCleanup(controls, T, True, 1)
        # Actual dedicated LOGIN, not SET ROLE on a privileged connection.
        # All SQL, role, wrapper and password are ephemeral CI fixtures.
        import psycopg2
        password = secrets.token_urlsafe(32)
        setup_sql = f"""
BEGIN;
SET LOCAL password_encryption = 'scram-sha-256';
CREATE ROLE {STATUS_ROLE} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB
 NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '{password}';
GRANT CONNECT ON DATABASE careerops TO {STATUS_ROLE};
SET ROLE careerops_owner;
CREATE FUNCTION careerops.operator_simulation_status() RETURNS jsonb
LANGUAGE sql STABLE SECURITY DEFINER SET search_path=pg_catalog,careerops AS $status$
 SELECT careerops.simulation_status('{T}'::uuid)
$status$;
REVOKE ALL ON FUNCTION careerops.operator_simulation_status() FROM PUBLIC;
GRANT USAGE ON SCHEMA careerops TO {STATUS_ROLE};
GRANT EXECUTE ON FUNCTION careerops.operator_simulation_status() TO {STATUS_ROLE};
RESET ROLE;
COMMIT;
"""
        setup = subprocess.run(
            ["docker", "compose", "-p", "careerops-j02-ci", "exec", "-T",
             "postgres", "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
             "-U", "postgres", "-d", "careerops"],
            input=setup_sql, capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "Dedicated reader provisioning failed: " +
                         setup.stderr.replace(password, "[redacted]")[:1000])
        # Remove fixture grants/function/role before the existing encrypted
        # restoration test; its schema-004 backup must remain unchanged.
        def remove_status_fixture():
            db("DROP FUNCTION careerops.operator_simulation_status(); "
               f"DROP OWNED BY {STATUS_ROLE}; DROP ROLE {STATUS_ROLE};")

        self.addCleanup(remove_status_fixture)
        postgres = docker("compose", "-p", "careerops-j02-ci", "ps", "-q", "postgres").stdout.strip()
        info = json.loads(docker("inspect", postgres).stdout)[0]
        network_info = info["NetworkSettings"]["Networks"]["careerops-j02-ci_database"]
        host = network_info["IPAddress"]
        self.assertTrue(ip_address(host).is_private)
        self.assertTrue(json.loads(docker("network", "inspect",
                                     "careerops-j02-ci_database").stdout)[0]["Internal"])

        def connect():
            # No port published. Plaintext is limited to disposable CI data;
            # real deployment must use verified TLS and managed secrets.
            return psycopg2.connect(host=host, dbname="careerops", user=STATUS_ROLE,
                                    password=password, connect_timeout=5, sslmode="disable")

        scope = make_read_only_scope(connect)
        with scope() as repository:
            self.assertTrue(repository.simulation_status()["emergency_stop"])

        # Test each denial with real dedicated LOGIN, without read-only mode:
        # privileges must independently deny access (not only transaction mode).
        for statement in (
            "SELECT * FROM careerops.profiles",
            f"SELECT careerops.simulation_status('{T}'::uuid)",
            f"SELECT careerops.approved_profile('{T}'::uuid)",
            f"SELECT careerops.set_controls('{T}'::uuid,false,10)",
            f"SELECT careerops.reserve_simulation('{T}'::uuid,1::bigint,'{T}'::uuid)",
            "SET ROLE careerops_runtime",
            "CREATE TABLE careerops.unauthorized(id integer)",
        ):
            connection = connect()
            try:
                with connection.cursor() as cursor:
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                        cursor.execute(statement)
            finally:
                connection.rollback()
                connection.close()
        print("PASS: dedicated SQL identity, tenant-bound status and denied writes/private reads",
              flush=True)
        image = next(line.strip().split()[1] for line in Path("compose.yaml").read_text().splitlines()
                     if line.strip().startswith("image: docker.n8n.io/n8nio/n8n:"))
        digest = image.rsplit("@sha256:", 1)[-1]
        self.assertRegex(digest, r"^[a-f0-9]{64}$")
        docker("pull", image, timeout=240)

        network = "careerops-ci-gate-" + uuid4().hex[:12]
        docker("network", "create", "--internal", "--driver", "bridge", network)
        self.addCleanup(docker, "network", "rm", network)
        info = json.loads(docker("network", "inspect", network).stdout)[0]
        self.assertIs(info["Internal"], True)
        gateways = [cfg.get("Gateway") for cfg in info["IPAM"]["Config"] if cfg.get("Gateway")]
        gateway = next(g for g in gateways if ip_address(g).version == 4 and ip_address(g).is_private)

        token = secrets.token_urlsafe(32)
        responses = []
        handler = make_status_handler(scope, token)

        class ObservedHandler(handler):
            def _json(self, code, payload):
                responses.append(code)
                super()._json(code, payload)

        server = HTTPServer((gateway, 0), ObservedHandler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        # Reuse the gate already proven by the independent n8n offline CI.
        workflow = runpy.run_path("scripts/n8n-ci-fixtures.py")["workflow"]
        url = f"http://{gateway}:{server.server_port}/v1/simulation-status"

        def run_case(case, secret, expected_code, allowed):
            responses.clear()
            fixture = workflow(case, {})
            fetch = fixture["nodes"][1]
            fetch["type"] = "n8n-nodes-base.httpRequest"
            fetch["typeVersion"] = 4.2
            fetch["parameters"] = {
                "method": "GET", "url": url, "sendHeaders": True,
                "headerParameters": {"parameters": [{"name": "Authorization", "value": "Bearer " + secret}]},
                "options": {"timeout": 60000, "redirect": {"redirect": {"followRedirects": False}}},
            }
            fixture["active"] = False
            with TemporaryDirectory() as work:
                source = Path(work) / "fixture.json"
                source.write_text(json.dumps(fixture), encoding="utf-8")
                # Only this disposable synthetic workflow is mounted, not the
                # repo or the real profile. Parent temp directory stays 0700.
                source.chmod(0o644)
                name = network + "-" + case
                try:
                    result = docker("run", "--rm", "--name", name,
                        "--network", network, "--cap-drop", "ALL",
                        "--security-opt", "no-new-privileges",
                        "-e", "N8N_DIAGNOSTICS_ENABLED=false",
                        "-e", "N8N_VERSION_NOTIFICATIONS_ENABLED=false",
                        "-e", "N8N_TEMPLATES_ENABLED=false",
                        "-e", "N8N_COMMUNITY_PACKAGES_ENABLED=false",
                        "-e", "N8N_BLOCK_ENV_ACCESS_IN_NODE=true",
                        "-e", "N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES=true",
                        "-e", 'NODES_EXCLUDE=["n8n-nodes-base.executeCommand","n8n-nodes-base.localFileTrigger","n8n-nodes-base.readWriteFile","n8n-nodes-base.code"]',
                        "-v", str(source) + ":/fixtures/workflow.json:ro",
                        "--entrypoint", "sh", image, "-ec",
                        'n8n import:workflow --input=/fixtures/workflow.json && n8n execute --id="$1"',
                        "sh", fixture["id"], check=False)
                finally:
                    docker("rm", "-f", name, check=False)
                logs = result.stdout + result.stderr
                # Do not log workflow details or generated credential.
                self.assertEqual(responses, [expected_code], f"{case}: unexpected HTTP responses")
                if allowed:
                    self.assertEqual(result.returncode, 0, f"{case}: runtime failed")
                    self.assertTrue("REVIEW_ONLY" in logs, f"{case}: missing review marker")
                else:
                    self.assertNotEqual(result.returncode, 0, f"{case}: unexpectedly accepted")
                    if expected_code == 200:
                        self.assertTrue("CAREEROPS_GATE_BLOCKED" in logs, f"{case}: missing block marker")
                print(f"PASS: n8n -> HTTP -> SQL {case}", flush=True)

        def reservations():
            return int(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{T}'"))

        # Independent private browser handler, same restricted DB identity,
        # different ephemeral authentication secret, loopback only.
        dashboard_password = secrets.token_urlsafe(32)
        dashboard_server = HTTPServer(("127.0.0.1", 0),
                                      make_dashboard_handler(scope, dashboard_password))
        dashboard_thread = Thread(target=dashboard_server.serve_forever, daemon=True)
        dashboard_thread.start()
        self.addCleanup(dashboard_server.server_close)
        self.addCleanup(dashboard_thread.join, 5)
        self.addCleanup(dashboard_server.shutdown)
        basic = "Basic " + b64encode(("operator:" + dashboard_password).encode()).decode()

        def dashboard(expected_used, expected_text):
            conn = HTTPConnection("127.0.0.1", dashboard_server.server_port, timeout=10)
            try:
                conn.request("GET", "/dashboard", headers={"Authorization": basic})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                page = response.read().decode()
                self.assertIn(f'data-metric="reserved">{expected_used}', page)
                self.assertIn('data-metric="sent">0', page)
                self.assertIn(expected_text, page)
            finally:
                conn.close()

        self.assertEqual(reservations(), 0)
        dashboard(0, "Arrêt d’urgence actif")
        self.assertEqual(reservations(), 0)
        run_case("stopped", token, 200, False)
        self.assertEqual(reservations(), 0)
        controls(T, False, 1)
        dashboard(0, "Simulation uniquement")
        run_case("allowed", token, 200, True)
        self.assertEqual(reservations(), 0, "read-only review must not consume quota")
        run_case("unauthorized", "invalid-" + secrets.token_urlsafe(32), 401, False)
        self.assertEqual(reservations(), 0)
        # Only the trusted test harness reserves a simulation.
        app = prepare(T, ingest(T, "n8n-http-quota"))
        self.assertEqual(reserve(T, app), "simulated")
        dashboard(1, "Quota de simulation épuisé")
        run_case("quota", token, 200, False)
        self.assertEqual(reservations(), 1)
        print("PASS: authenticated dashboard -> dedicated SQL, stopped/allowed/quota, zero extra reservations", flush=True)
        controls(T, True, 1)
        with scope() as repository:
            self.assertEqual(repository.simulation_status()["applications_sent"], 0)


