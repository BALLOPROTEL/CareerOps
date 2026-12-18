"""Wire-level tests with disposable data and no outside network."""
from base64 import b64encode
from contextlib import nullcontext
from http.client import HTTPConnection
from http.server import HTTPServer
from threading import Thread
import unittest

from careerops.dashboard_web import make_dashboard_handler, render_preview

PASSWORD = "fixture_" + "x" * 40
AUTH = "Basic " + b64encode(("operator:" + PASSWORD).encode()).decode()
STATUS = {"mode": "simulation", "quota_day": "2026-12-18", "emergency_stop": True,
          "daily_limit": 10, "simulated_today": 0, "applications_sent": 0}


class Repo:
    def __init__(self):
        self.raw = dict(STATUS)
        self.reads = 0

    def simulation_status(self):
        self.reads += 1
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw


class DashboardWebTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.server = HTTPServer(("127.0.0.1", 0),
                                 make_dashboard_handler(lambda: nullcontext(self.repo), PASSWORD))
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def call(self, method="GET", path="/dashboard", auth=AUTH, body=None):
        headers = {} if auth is None else {"Authorization": auth}
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request(method, path, body=body, headers=headers)
            response = conn.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(response.getheader("X-Frame-Options"), "DENY")
            self.assertIn("script-src 'none'", response.getheader("Content-Security-Policy"))
            return response.status, response.read().decode(), response.getheaders()
        finally:
            conn.close()

    def test_operator_view_and_stop(self):
        code, page, _ = self.call()
        self.assertEqual(code, 200)
        self.assertIn("Arrêt d’urgence actif", page)
        self.assertIn('data-metric="reserved">0', page)
        self.assertIn('data-metric="remaining">10', page)
        self.assertIn('data-metric="sent">0', page)
        self.assertIn("Non mesuré", page)
        self.assertNotIn(PASSWORD, page)
        for forbidden in ("<script", "<form", "<iframe", "http://", "https://"):
            self.assertNotIn(forbidden, page)
        self.assertEqual(self.repo.reads, 1)

    def test_quota_and_above_limit(self):
        for used, remains in ((1, 9), (10, 0), (12, 0)):
            self.repo.raw.update(emergency_stop=False, simulated_today=used)
            code, page, _ = self.call()
            self.assertEqual(code, 200)
            self.assertIn(f'data-metric="remaining">{remains}', page)
            self.assertIn("Simulation uniquement" if remains else "Quota de simulation épuisé", page)
            self.assertIn("Aucun envoi réel autorisé", page)

    def test_reject_unauthorized_wrong_path_write_body(self):
        for auth in (None, "Basic wrong", "Bearer " + PASSWORD):
            code, _, headers = self.call(auth=auth)
            self.assertEqual(code, 401)
            self.assertTrue(any(key == "WWW-Authenticate" for key, _ in headers))
        self.assertEqual(self.call(path="/dashboard?tenant=other")[0], 404)
        self.assertEqual(self.call(path="/v1/simulation-status")[0], 404)
        self.assertEqual(self.call(method="POST", body="{}")[0], 405)
        self.assertEqual(self.call(body="{}")[0], 400)
        self.assertEqual(self.repo.reads, 0)

    def test_duplicate_auth_blocked(self):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.putrequest("GET", "/dashboard")
            conn.putheader("Authorization", AUTH)
            conn.putheader("Authorization", "Basic bad")
            conn.endheaders()
            r = conn.getresponse()
            self.assertEqual(r.status, 401)
            r.read()
            self.assertEqual(self.repo.reads, 0)
        finally:
            conn.close()

    def test_failure_does_not_render_stale_permissive_data(self):
        for raw in (dict(STATUS, mode="live"), dict(STATUS, applications_sent=1),
                    dict(STATUS, quota_day="<script>"), RuntimeError("private data")):
            self.repo.raw = raw
            code, page, _ = self.call()
            self.assertEqual(code, 503)
            self.assertEqual(page, "État indisponible — aucune action autorisée")

    def test_offline_preview_label(self):
        page = render_preview(STATUS)
        self.assertIn("Aperçu hors connexion", page)
        self.assertIn("pas de connexion en direct au VPS", page)
        self.assertIn("Non mesuré", page)

    def test_weak_password_rejected(self):
        for password in ("short", "x" * 31, "😀" * 40):
            with self.assertRaises(ValueError):
                make_dashboard_handler(lambda: nullcontext(self.repo), password)
