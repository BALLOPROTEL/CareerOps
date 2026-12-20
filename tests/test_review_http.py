from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from threading import Event, Thread
import unittest
from unittest.mock import Mock, patch

from careerops.review_http import REVIEW_PATH, make_review_handler
from test_review_batch import OFFER, ReadRepository, bundle

TOKEN = "fixture_" + "x" * 40
AUTH = {"Authorization": "Bearer " + TOKEN}


class ReviewHTTPTests(unittest.TestCase):
    def setUp(self):
        self.repo = ReadRepository()
        self.opened = 0

        @contextmanager
        def scope():
            self.opened += 1
            yield self.repo

        self.offers = [OFFER]
        handler = make_review_handler(scope, self.offers, TOKEN)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.server.shutdown)

    def call(self, method="POST", path=REVIEW_PATH, headers=None, body=None, *, duplicate=False):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            if duplicate:
                conn.putrequest(method, path)
                conn.putheader("Authorization", AUTH["Authorization"])
                conn.putheader("Authorization", AUTH["Authorization"])
                conn.endheaders()
            else:
                conn.request(method, path, headers=AUTH if headers is None else headers, body=body)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("Connection"), "close")
            return response.status, json.loads(raw) if raw else None
        finally:
            conn.close()

    def test_exact_aggregate_no_private_data(self):
        with patch("careerops.review_batch.compose_draft", return_value=bundle()):
            status, result = self.call()
        self.assertEqual(status, 200)
        self.assertEqual(result, {"result": "REVIEW_ONLY", "offers": 1, "drafts": 1,
                                 "review": 0, "duplicate": 0, "deferred": 0,
                                 "reservations_created": 0, "applications_sent": 0})
        self.assertEqual(self.opened, 1)
        self.assertEqual(self.repo.state["simulated_today"], 0)

    def test_unauthorized_wrong_route_method_body_and_duplicate_before_scope(self):
        for method, path, headers, body, duplicate, expected in (
            ("POST", REVIEW_PATH, {}, None, False, 401),
            ("POST", REVIEW_PATH, {"Authorization": "Bearer other"}, None, False, 401),
            ("POST", REVIEW_PATH, AUTH, None, True, 401),
            ("POST", REVIEW_PATH + "?tenant=other", AUTH, None, False, 404),
            ("POST", REVIEW_PATH, AUTH, "unexpected", False, 400),
            ("POST", REVIEW_PATH, {**AUTH, "Expect": "100-continue"}, None, False, 400),
            ("POST", REVIEW_PATH, {**AUTH, "Transfer-Encoding": "chunked"}, None, False, 400),
            ("GET", REVIEW_PATH, AUTH, None, False, 405),
            ("HEAD", REVIEW_PATH, AUTH, None, False, 405),
        ):
            with self.subTest(method=method, path=path, expected=expected):
                status, _ = self.call(method, path, headers, body, duplicate=duplicate)
                self.assertEqual(status, expected)
        self.assertEqual(self.opened, 0)

    def test_stop_and_quota_rechecked_server_side(self):
        for change in ({"emergency_stop": True}, {"simulated_today": 10}):
            self.repo.state.update(emergency_stop=False, simulated_today=0)
            self.repo.state.update(change)
            status, result = self.call()
            self.assertEqual((status, result), (409, {"error": "review_blocked"}))

    def test_backend_exception_and_invalid_summary_are_sanitized(self):
        with patch("careerops.review_http.prepare_review_batch", side_effect=ValueError("PRIVATE")):
            self.assertEqual(self.call(), (503, {"error": "review_unavailable"}))
        invalid = Mock()
        invalid.summary.return_value = {"result": "REVIEW_ONLY", "secret": "PRIVATE"}
        with patch("careerops.review_http.prepare_review_batch", return_value=invalid):
            self.assertEqual(self.call(), (503, {"error": "review_unavailable"}))

    def test_nonblocking_generation_slot(self):
        entered, release = Event(), Event()

        def slow(*args):
            entered.set()
            if not release.wait(5):
                raise TimeoutError("fixture")
            return bundle()

        first = []
        with patch("careerops.review_batch.compose_draft", side_effect=slow):
            worker = Thread(target=lambda: first.append(self.call()), daemon=True)
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                self.assertEqual(self.call(), (429, {"error": "review_busy"}))
                self.assertEqual(self.opened, 1)
            finally:
                release.set()
                worker.join(5)
        self.assertEqual(first[0][0], 200)

    def test_factory_rejects_bad_token_and_batch(self):
        for token in ("short", "x" * 31, "x" * 32 + " ", "é" * 32):
            with self.assertRaises(ValueError):
                make_review_handler(None, [OFFER], token)
        with self.assertRaises(ValueError):
            make_review_handler(None, [{"url": "https://example.invalid"}], TOKEN)
