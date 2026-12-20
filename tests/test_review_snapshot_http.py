from contextlib import nullcontext
from datetime import timedelta
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from careerops.review_http import REVIEW_PATH, make_snapshot_review_handler
from careerops.review_sources import load_review_snapshot
from test_review_batch import ReadRepository, bundle
from test_review_sources import BOARD, NOW, encode

TOKEN = "fixture_" + "q" * 40


class ReviewSnapshotHTTPTests(unittest.TestCase):
    def setUp(self):
        raw = encode()
        self.snapshot = load_review_snapshot(raw, expected_sha256=sha256(raw).hexdigest(),
                                             approved_boards=(BOARD,), now=NOW)
        self.clock = Mock(return_value=NOW)
        self.repository = ReadRepository()
        self.scope = Mock(side_effect=lambda: nullcontext(self.repository))
        handler = make_snapshot_review_handler(self.scope, self.snapshot, TOKEN, clock=self.clock)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.shutdown)

    def call(self, token=TOKEN):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=4)
        try:
            conn.request("POST", REVIEW_PATH, headers={"Authorization": "Bearer " + token})
            resp = conn.getresponse()
            self.assertEqual(resp.getheader("Cache-Control"), "no-store")
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def test_expired_before_request_never_opens_sql(self):
        self.clock.return_value = NOW + timedelta(hours=25)
        self.assertEqual(self.call("invalid"), (401, {"error": "unauthorized"}))
        self.clock.assert_called_once()  # startup only
        self.assertEqual(self.call(), (409, {"error": "review_blocked"}))
        self.scope.assert_not_called()

    def test_expiry_during_render_discards_entire_result(self):
        def render(*_):
            self.clock.return_value = NOW + timedelta(hours=25)
            return bundle()
        with patch("careerops.review_batch.compose_draft", side_effect=render) as renderer:
            self.assertEqual(self.call(), (409, {"error": "review_blocked"}))
        renderer.assert_called_once()
        self.scope.assert_called_once()
        self.assertEqual(self.call(), (409, {"error": "review_blocked"}))
        self.scope.assert_called_once()

    def test_fresh_snapshot_only_aggregate(self):
        with patch("careerops.review_batch.compose_draft", return_value=bundle()):
            status, body = self.call()
        self.assertEqual(status, 200)
        self.assertEqual(body["drafts"], 1)
        self.assertEqual(body["offers"], 1)
        self.assertEqual(body["applications_sent"], 0)
        self.assertEqual(body["reservations_created"], 0)
        self.assertNotIn("Junior DevOps", json.dumps(body))
        self.scope.assert_called_once()

    def test_expired_startup_refused(self):
        self.clock.return_value = NOW + timedelta(hours=25)
        with self.assertRaises(PermissionError):
            make_snapshot_review_handler(self.scope, self.snapshot, TOKEN, clock=self.clock)
        self.scope.assert_not_called()
