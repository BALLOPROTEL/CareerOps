"""Actual n8n -> HTTP -> PostgreSQL status proof in disposable CI only.

The HTTP server and all generated credentials/workflows are temporary fixtures.
The API has no write route, and the n8n container receives no DB credential or
Docker socket. This is not a deployment recipe.
"""
from contextlib import nullcontext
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

T = "00000000-0000-4000-8000-000000000011"


class StatusRepo:
    def simulation_status(self):
        # The existing integration helper uses the isolated CI PostgreSQL
        # project and SET ROLE careerops_runtime, never a VPS connection.
        return json.loads(db(f"SELECT careerops.simulation_status('{T}')", runtime=True))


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
        handler = make_status_handler(lambda: nullcontext(StatusRepo()), token)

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

        self.assertEqual(reservations(), 0)
        run_case("stopped", token, 200, False)
        self.assertEqual(reservations(), 0)
        controls(T, False, 1)
        run_case("allowed", token, 200, True)
        self.assertEqual(reservations(), 0, "read-only review must not consume quota")
        run_case("unauthorized", "invalid-" + secrets.token_urlsafe(32), 401, False)
        self.assertEqual(reservations(), 0)
        # Only the trusted test harness reserves a simulation.
        app = prepare(T, ingest(T, "n8n-http-quota"))
        self.assertEqual(reserve(T, app), "simulated")
        run_case("quota", token, 200, False)
        self.assertEqual(reservations(), 1)
        controls(T, True, 1)
        self.assertEqual(StatusRepo().simulation_status()["applications_sent"], 0)
