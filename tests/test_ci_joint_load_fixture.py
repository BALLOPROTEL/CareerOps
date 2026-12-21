"""Local proof and fail-closed regression tests for bounded private load probes."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
import secrets
import json
import http.client
from io import BytesIO
from types import SimpleNamespace
import shutil
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
import unittest
from unittest.mock import patch, Mock

from scripts import ci_joint_load_fixture as load
from careerops.n8n_status_bridge import build_private_https_server
from careerops.review_http import make_review_handler
from careerops.status_http import make_status_handler


def require(ok, label):
    if not ok:
        raise ValueError(label)


class LoadFixtureTest(unittest.TestCase):
    def test_validate_proof(self):
        proof = dict(status_overflow=4, review_overflow=4, review_success=1,
                     review_busy=3, review_max_ms=120)
        load.validate_proof(require, proof)
        for changes in ({"review_busy": 0}, {"review_overflow": 3},
                        {"review_success": True}, {"review_max_ms": 10001},
                        {"review_busy": 4}, {"other": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                load.validate_proof(require, {**proof, **changes})

    def test_overflow_rejects_timeout_cert_and_success(self):
        ep = Mock()
        ep.connection.side_effect = ConnectionResetError
        load.overflow(ep)
        for error in (TimeoutError, ssl.SSLCertVerificationError, ConnectionRefusedError):
            ep.connection.side_effect = error
            with self.assertRaises(error):
                load.overflow(ep)
        ep.connection.side_effect = None
        with self.assertRaises(ValueError):
            load.overflow(ep)
        ep.connection.return_value.close.assert_called_once()

    def test_recovery_does_not_retry_bad_http(self):
        ep = Mock()
        client = ep.connection.return_value
        with patch.object(load, "response", return_value=(503, {"error": "unavailable"})):
            with self.assertRaises(ValueError):
                load.recover(ep, "unused", 200, {"ok": True})
        ep.connection.assert_called_once()
        client.close.assert_called_once()

    def test_strict_json_types_codes(self):
        with self.assertRaises(ValueError):
            load.exact((200, {"value": True}), 200, {"value": 1})
        with self.assertRaises(ValueError):
            load.exact((200, {"error": "review_busy"}), 429, load.BUSY)

    def _wire_response(self, payload, *, declared=None, extra_headers=b"", code=200):
        # Exercise CPython's actual HTTPResponse parser, not a mock read().
        size = len(payload) if declared is None else declared
        wire = (f"HTTP/1.1 {code} Test\r\nContent-Length: {size}\r\n".encode("ascii")
                + b"Cache-Control: no-store\r\nContent-Type: application/json\r\nConnection: close\r\n"
                + extra_headers + b"\r\n" + payload)
        sock = Mock()
        sock.makefile.return_value = BytesIO(wire)
        parsed = http.client.HTTPResponse(sock)
        parsed.begin()
        client = Mock()
        client.getresponse.return_value = parsed
        return client, parsed

    def test_wire_body_rejects_surplus_and_short_framing(self):
        body = b'{"ok":true}'
        endpoint = SimpleNamespace(method="GET", path="/v1/simulation-status")
        # Reproduce the original defect: framed read ignores the trailing byte.
        _, original = self._wire_response(body + b"x", declared=len(body))
        with original:
            self.assertEqual(original.read(len(body) + 1), body)
        for payload in (body + b"x", body + b" ", body + b"\r\nHTTP/1.1 200 Test\r\n", body[:-1]):
            with self.subTest(payload=payload):
                client, parsed = self._wire_response(payload, declared=len(body))
                with self.assertRaises(ValueError):
                    load.response(client, endpoint, secrets.token_urlsafe(32))
                self.assertTrue(parsed.isclosed())
        client, parsed = self._wire_response(body)
        self.assertEqual(load.response(client, endpoint, secrets.token_urlsafe(32)), (200, {"ok": True}))
        self.assertTrue(parsed.isclosed())

    def test_wire_body_requires_unambiguous_bounded_framing(self):
        body = b'{"error":"review_busy"}'
        endpoint = SimpleNamespace(method="POST", path="/v1/review-batch")
        for extra in (b"Content-Length: 23\r\n", b"Transfer-Encoding: chunked\r\n",
                      b"Connection: keep-alive\r\n"):
            with self.subTest(extra=extra):
                client, parsed = self._wire_response(body, extra_headers=extra, code=429)
                with self.assertRaises(ValueError):
                    load.response(client, endpoint, secrets.token_urlsafe(32))
                self.assertTrue(parsed.isclosed())
        for size in (0, 1025):
            client, parsed = self._wire_response(body, declared=size, code=429)
            with self.assertRaises(ValueError):
                load.response(client, endpoint, secrets.token_urlsafe(32))
            self.assertTrue(parsed.isclosed())
        client, parsed = self._wire_response(body, code=429)
        self.assertEqual(load.response(client, endpoint, secrets.token_urlsafe(32)), (429, load.BUSY))
        self.assertTrue(parsed.isclosed())

    def test_wire_body_requires_eof_and_propagates_timeout(self):
        body = b'{"ok":true}'
        client, parsed = self._wire_response(body)
        endpoint = SimpleNamespace(method="GET", path="/v1/simulation-status")
        with patch.object(parsed.fp, "read", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                load.response(client, endpoint, secrets.token_urlsafe(32))
        self.assertTrue(parsed.isclosed())

    def _runner_fixture(self, *, changed=False, wrong_proof=False):
        state, calls = {}, []
        peer_ids = {"bridge-id", "review-id"}
        net = dict(Internal=True, Containers={key: {} for key in peer_ids})
        tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
        image = "sha256:" + secrets.token_hex(32)

        def controls(stop, limit):
            state.update(mode="simulation", quota_day="2026-12-21", emergency_stop=stop,
                         daily_limit=limit, simulated_today=1, applications_sent=0)

        def docker(label, *args, **kwargs):
            calls.append(label)
            if args[:2] == ("image", "inspect"):
                return SimpleNamespace(stdout=image, returncode=0)
            if args[:2] == ("network", "inspect"):
                return SimpleNamespace(stdout=json.dumps([net]), returncode=0)
            if args[:2] == ("container", "inspect"):
                return SimpleNamespace(stdout="", returncode=1)
            if args[0] == "run":
                self.assertNotIn(tokens[0], args)
                self.assertNotIn(tokens[1], args)
                self.assertEqual(json.loads(kwargs["data"])["bridge_token"], tokens[0])
                proof = dict(status_overflow=4, review_overflow=4, review_success=1,
                             review_busy=0 if wrong_proof else 3, review_max_ms=70)
                return SimpleNamespace(stdout="PASS_LOAD:" + json.dumps(proof), returncode=0)
            raise AssertionError("Unexpected Docker action")

        fingerprints = iter(["initial", "changed" if changed else "initial"])
        def call():
            return load.qualify_load(docker, require, controls, lambda: state.copy(),
                                     lambda: next(fingerprints), [], "isolated-network",
                                     SimpleNamespace(bridge_app="172.20.0.2", review_app="172.20.0.3"),
                                     peer_ids, "/tmp/test-bridge-ca", "/tmp/test-review-ca", *tokens,
                                     image)

        return call, state, calls

    def test_runner_restores_controls_and_fingerprints(self):
        call, state, calls = self._runner_fixture()
        call()
        self.assertIn("load peer cleanup", calls)
        self.assertIs(state["emergency_stop"], True)
        self.assertEqual(state["daily_limit"], 1)

    def test_runner_restores_stop_on_bad_proof_or_mutation(self):
        for options in ({"changed": True}, {"wrong_proof": True}):
            call, state, calls = self._runner_fixture(**options)
            with self.assertRaises(ValueError):
                call()
            self.assertIn("load peer cleanup", calls)
            self.assertIs(state["emergency_stop"], True)
            self.assertEqual(state["daily_limit"], 1)

    @unittest.skipUnless(shutil.which("openssl"), "OpenSSL needed for local TLS proof")
    def test_real_tls_workers_and_review_lock_with_synthetic_backend(self):
        status_token, review_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        state = {"mode": "simulation", "quota_day": "2026-12-21", "emergency_stop": False,
                 "daily_limit": 2, "simulated_today": 1, "applications_sent": 0}
        summary = {"result": "REVIEW_ONLY", "offers": 0, "drafts": 0, "review": 0,
                   "duplicate": 0, "deferred": 0, "reservations_created": 0, "applications_sent": 0}

        class Repository:
            def simulation_status(self):
                return state.copy()

        @contextmanager
        def scope():
            yield Repository()

        def render(*_):
            # Test only: make lock contention observable deterministically.
            sleep(0.15)
            return Mock(summary=lambda: summary)

        with TemporaryDirectory() as temp, ExitStack() as stack:
            endpoints = []
            for label, method, path, handler in (
                ("bridge", "GET", "/v1/simulation-status", make_status_handler(scope, status_token)),
                ("review", "POST", "/v1/review-batch", make_review_handler(scope, [], review_token)),
            ):
                cert, key = Path(temp, label + ".pem"), Path(temp, label + ".key")
                subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                                "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                                "-keyout", str(key), "-out", str(cert)],
                               check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
                server = stack.enter_context(build_private_https_server(handler, address="127.0.0.1",
                                                                         cert_file=cert, key_file=key))
                thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
                thread.start()
                stack.callback(thread.join, 2)
                stack.callback(server.shutdown)
                endpoints.append(load.Endpoint("localhost", server.server_port, path, method, str(cert)))
            bridge, review = endpoints
            with patch("careerops.review_http.prepare_review_batch", side_effect=render):
                self.assertEqual(load.saturation(bridge, review, status_token, review_token,
                                                 (200, state), (200, summary)), 4)
                self.assertEqual(load.saturation(review, bridge, review_token, status_token,
                                                 (200, summary), (200, state)), 4)
                success, busy, elapsed = load.contention(review, review_token, summary)
                self.assertGreaterEqual(success, 1)
                self.assertGreaterEqual(busy, 1)
                self.assertEqual(success + busy, 4)
                self.assertGreaterEqual(elapsed, 0)
