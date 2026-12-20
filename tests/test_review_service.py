from contextlib import nullcontext
from http.client import HTTPSConnection
import json
from pathlib import Path
import socket
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
import unittest
from unittest.mock import Mock, patch

from careerops.n8n_status_bridge import MAX_WORKERS
from careerops.review_http import REVIEW_PATH
from careerops.review_service import build_https_review
from test_review_batch import OFFER, ReadRepository, bundle

TOKEN = "fixture_" + "r" * 40


class ReviewServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        work = TemporaryDirectory()
        cls.addClassCleanup(work.cleanup)
        cls.cert, cls.key = Path(work.name) / "cert.pem", Path(work.name) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=review-fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(cls.key), "-out", str(cls.cert)],
                       capture_output=True, check=True, timeout=30)

    def setUp(self):
        self.repository = ReadRepository()
        self.scope = Mock(side_effect=lambda: nullcontext(self.repository))
        self.server = build_https_review(self.scope, [OFFER], TOKEN, address="127.0.0.1",
                                         cert_file=self.cert, key_file=self.key)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)

    def call(self, method="POST", path=REVIEW_PATH, token=TOKEN, *,
             host="127.0.0.1", trusted=True):
        ctx = ssl.create_default_context(cafile=str(self.cert)) if trusted else ssl.create_default_context()
        conn = HTTPSConnection(host, self.server.server_port, context=ctx, timeout=4)
        try:
            conn.request(method, path, headers={"Authorization": "Bearer " + token})
            resp = conn.getresponse()
            self.assertEqual(resp.getheader("Cache-Control"), "no-store")
            self.assertEqual(resp.getheader("Connection"), "close")
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def test_exact_aggregate_and_separate_auth(self):
        self.assertEqual(self.call(token="fixture_" + "s" * 40),
                         (401, {"error": "unauthorized"}))
        self.assertEqual(self.call("GET", "/v1/simulation-status")[0], 405)
        self.assertEqual(self.call(path="/v1/simulation-status")[0], 404)
        self.scope.assert_not_called()
        with patch("careerops.review_batch.compose_draft", return_value=bundle()):
            status, body = self.call()
        self.assertEqual(status, 200)
        self.assertEqual(body, {"result": "REVIEW_ONLY", "offers": 1, "drafts": 1,
                                "review": 0, "duplicate": 0, "deferred": 0,
                                "reservations_created": 0, "applications_sent": 0})
        self.scope.assert_called_once()

    def test_wrong_name_untrusted_and_plaintext_before_sql(self):
        for kwargs in ({"host": "localhost"}, {"trusted": False}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ssl.SSLCertVerificationError):
                self.call(**kwargs)
        with socket.create_connection(self.server.server_address, timeout=4) as raw:
            raw.sendall(b"POST /v1/review-batch HTTP/1.1\r\nHost: localhost\r\n\r\n")
            try:
                self.assertEqual(raw.recv(4096), b"")
            except ConnectionResetError:
                pass
        self.scope.assert_not_called()

    def test_idle_tcp_does_not_block_independent_tls(self):
        with socket.create_connection(self.server.server_address, timeout=4):
            self.assertEqual(self.call(token="invalid")[0], 401)
            self.scope.assert_not_called()
            with patch("careerops.review_batch.compose_draft", return_value=bundle()):
                self.assertEqual(self.call()[0], 200)

    def test_worker_limit_closes_excess_and_recovers(self):
        # Observe accepted work, not timing-based assumptions about accept().
        accepted = Event()
        processed = 0
        complete = Event()
        finished = 0
        original = self.server.process_request
        original_thread = self.server.process_request_thread

        def observe(request, peer):
            nonlocal processed
            original(request, peer)
            processed += 1
            if processed == MAX_WORKERS:
                accepted.set()

        def observe_thread(request, peer):
            nonlocal finished
            original_thread(request, peer)
            # Event only used after all blocked handshakes close. The GIL is
            # not a synchronization contract, so count through a lock.
            with lock:
                finished += 1
                if finished == MAX_WORKERS:
                    complete.set()

        lock = Lock()
        self.server.process_request = observe
        self.server.process_request_thread = observe_thread
        raw = []
        try:
            for _ in range(MAX_WORKERS):
                raw.append(socket.create_connection(self.server.server_address, timeout=4))
            self.assertTrue(accepted.wait(3))
            with socket.create_connection(self.server.server_address, timeout=4) as excess:
                try:
                    self.assertEqual(excess.recv(1), b"")
                except ConnectionResetError:
                    pass
            self.scope.assert_not_called()
        finally:
            for connection in raw:
                connection.close()
        self.assertTrue(complete.wait(4))
        self.assertEqual(self.call(token="invalid")[0], 401)
        self.scope.assert_not_called()

    def test_no_public_wildcard_or_ipv6_listener(self):
        for address in ("0.0.0.0", "8.8.8.8", "::1"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                build_https_review(self.scope, [OFFER], TOKEN, address=address,
                                   cert_file=self.cert, key_file=self.key)
        for port in (True, -1, 65536):
            with self.subTest(port=port), self.assertRaises(ValueError):
                build_https_review(self.scope, [OFFER], TOKEN, address="127.0.0.1",
                                   port=port, cert_file=self.cert, key_file=self.key)
