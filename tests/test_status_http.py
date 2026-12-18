"""Local wire-level tests; no account, network provider or data store."""
from contextlib import nullcontext
from http.client import HTTPConnection
from http.server import HTTPServer
import json
from threading import Thread
import unittest

from careerops.status_http import make_status_handler

TOKEN = "fixture_" + "x" * 40
STATUS = {"mode": "simulation", "quota_day": "2026-12-18",
          "emergency_stop": True, "daily_limit": 10,
          "simulated_today": 0, "applications_sent": 0}


class Repo:
    def __init__(self):
        self.raw = dict(STATUS)
        self.reads = 0

    def simulation_status(self):
        self.reads += 1
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw


class StatusHttpTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.server = HTTPServer(("127.0.0.1", 0), make_status_handler(lambda: nullcontext(self.repo), TOKEN))
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def call(self, method="GET", path="/v1/simulation-status", token=TOKEN, body=None, extra=None):
        headers = {} if token is None else {"Authorization": "Bearer " + token}
        if extra:
            headers.update(extra)
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request(method, path, body=body, headers=headers)
            r = conn.getresponse()
            self.assertEqual(r.getheader("Cache-Control"), "no-store")
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_exact_status_stopped_allowed_quota(self):
        for stop, used in ((True, 0), (False, 1), (False, 10)):
            self.repo.raw.update(emergency_stop=stop, simulated_today=used)
            self.assertEqual(self.call(), (200, self.repo.raw))
        self.assertEqual(self.repo.reads, 3)

    def test_unauthorized_wrong_path_method_and_body_do_not_read(self):
        self.assertEqual(self.call(token=None)[0], 401)
        self.assertEqual(self.call(token="wrong")[0], 401)
        self.assertEqual(self.call(path="/v1/simulation-status?tenant=other")[0], 404)
        self.assertEqual(self.call(method="POST", body="{}")[0], 405)
        self.assertEqual(self.call(body="{}")[0], 400)
        self.assertEqual(self.repo.reads, 0)

    def test_duplicate_auth_header(self):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.putrequest("GET", "/v1/simulation-status")
            conn.putheader("Authorization", "Bearer " + TOKEN)
            conn.putheader("Authorization", "Bearer bad")
            conn.endheaders()
            r = conn.getresponse()
            self.assertEqual(r.status, 401)
            r.read()
            self.assertEqual(self.repo.reads, 0)
        finally:
            conn.close()

    def test_bad_status_or_backend_failure_is_generic_and_closed(self):
        for patch in ({"mode": "live"}, {"applications_sent": 1},
                      {"emergency_stop": "false"}, {"daily_limit": 11},
                      {"simulated_today": True}, {"quota_day": "yesterday"},
                      {"private": "must-not-leak"}):
            self.repo.raw = dict(STATUS, **patch)
            self.assertEqual(self.call(), (503, {"error": "status_unavailable"}))
        self.repo.raw = RuntimeError("private backend exception")
        self.assertEqual(self.call(), (503, {"error": "status_unavailable"}))

    def test_reject_weak_secret(self):
        for token in ("short", "x" * 31, "😀" * 40, "x" * 31 + "\n"):
            with self.assertRaises(ValueError):
                make_status_handler(lambda: nullcontext(self.repo), token)
