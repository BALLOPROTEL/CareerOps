from contextlib import nullcontext
from http.client import HTTPSConnection
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import MagicMock

from careerops.n8n_status_bridge import (BRIDGE_ROLE, bridge_connection_factory,
                                         build_https_bridge, make_bridge_scope)
SECRET = "fixture_" + "a" * 40
STATUS = {"mode": "simulation", "quota_day": "2026-12-19", "emergency_stop": True,
          "daily_limit": 10, "simulated_today": 0, "applications_sent": 0}


class BridgeRepositoryTests(unittest.TestCase):
    def connection(self, role=BRIDGE_ROLE):
        conn = MagicMock()
        conn.autocommit = False
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(role, role, "on"), (STATUS,)]
        return conn, cursor

    def test_fixed_role_verified_postgres(self):
        with TemporaryDirectory() as work:
            ca = Path(work) / "ca.pem"
            ca.write_text("fixture")
            driver = MagicMock()
            factory = bridge_connection_factory("172.19.0.2", ca, SECRET, connector=driver)
            factory()
            args = driver.call_args.kwargs
            self.assertEqual(args["user"], BRIDGE_ROLE)
            self.assertEqual(args["hostaddr"], "172.19.0.2")
            self.assertEqual(args["sslmode"], "verify-full")
            self.assertEqual(args["sslrootcert"], str(ca))
            with self.assertRaises(ValueError):
                bridge_connection_factory("8.8.8.8", ca, SECRET, connector=driver)

    def test_gate_scope_has_no_dashboard_activity_or_writes(self):
        conn, cursor = self.connection()
        with make_bridge_scope(lambda: conn)() as repo:
            self.assertEqual(repo.simulation_status(), STATUS)
            self.assertFalse(hasattr(repo, "dashboard_activity"))
            self.assertFalse(hasattr(repo, "reserve_simulation"))
        self.assertEqual(cursor.execute.call_args.args[0], "SELECT careerops.operator_simulation_status()")
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()
        conn.commit.assert_not_called()

    def test_other_roles_rejected_and_closed(self):
        for role in ("careerops_status_reader", "careerops_runtime", "postgres"):
            conn, _ = self.connection(role)
            with self.subTest(role=role), self.assertRaises(ValueError), make_bridge_scope(lambda: conn)():
                self.fail("Unexpected identity")
            conn.rollback.assert_called_once()
            conn.close.assert_called_once()

    def test_backend_failure_rolls_back(self):
        conn, _ = self.connection()
        with self.assertRaises(RuntimeError), make_bridge_scope(lambda: conn)():
            raise RuntimeError("fixture")
        conn.rollback.assert_called_once()
        conn.close.assert_called_once()


class BridgeHTTPSTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.cert, cls.key = Path(work.name) / "cert.pem", Path(work.name) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(cls.key), "-out", str(cls.cert)],
                       capture_output=True, check=True, timeout=30)

    def setUp(self):
        repo = MagicMock()
        repo.simulation_status.return_value = STATUS
        self.scope = MagicMock(side_effect=lambda: nullcontext(repo))
        self.server = build_https_bridge(self.scope, SECRET, address="127.0.0.1",
                                         cert_file=self.cert, key_file=self.key)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def request(self, method="GET", token=SECRET, *, host="127.0.0.1", trusted=True):
        ctx = ssl.create_default_context(cafile=str(self.cert)) if trusted else ssl.create_default_context()
        conn = HTTPSConnection(host, self.server.server_port, context=ctx, timeout=2)
        try:
            conn.request(method, "/v1/simulation-status", headers={"Authorization": "Bearer " + token})
            resp = conn.getresponse()
            self.assertEqual(resp.getheader("Cache-Control"), "no-store")
            return resp.status, resp.read()
        finally:
            conn.close()

    def test_https_gate_and_no_read_for_rejections(self):
        self.assertEqual(self.request(token="invalid")[0], 401)
        self.assertEqual(self.request(method="POST")[0], 405)
        self.scope.assert_not_called()
        status, body = self.request()
        self.assertEqual(status, 200)
        self.assertIn(b'"emergency_stop":true', body)
        self.scope.assert_called_once()

    def test_untrusted_or_wrong_name_fails_before_sql(self):
        for kwargs in ({"trusted": False}, {"host": "localhost"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ssl.SSLCertVerificationError):
                self.request(**kwargs)
        self.scope.assert_not_called()

    def test_idle_tcp_does_not_block_tls_request(self):
        with socket.create_connection(self.server.server_address, timeout=2):
            self.assertEqual(self.request(token="invalid")[0], 401)
            self.scope.assert_not_called()
            self.assertEqual(self.request()[0], 200)

    def test_no_public_bind(self):
        with self.assertRaises(ValueError):
            build_https_bridge(self.scope, SECRET, address="0.0.0.0",
                               cert_file=self.cert, key_file=self.key)
