"""Read-only business routes, strict projection, escaped text and error handling."""
from base64 import b64encode
from contextlib import nullcontext
from http.client import HTTPConnection
from http.server import HTTPServer
from threading import Thread
import unittest
from copy import deepcopy

from careerops.dashboard_activity import PAGES, canonical_business_path, read_activity
from careerops.dashboard_web import make_dashboard_handler, render_preview

PASSWORD = "fixture_" + "x" * 40
AUTH = "Basic " + b64encode(("operator:" + PASSWORD).encode()).decode()
STATUS = {"mode": "simulation", "quota_day": "2026-12-19", "emergency_stop": True,
          "daily_limit": 10, "simulated_today": 0, "applications_sent": 0}
STAMP = "2026-12-19T00:00:00Z"
OFFER = {"id": 1, "employer": "Fictional employer & co", "title": "<script>fixture</script>", "created_at": STAMP}
FIXTURE = {
    "offer_count": 1, "offers": [OFFER],
    "application_count": 1, "applications": [{**OFFER, "channel": "portal", "status": "prepared"}],
    "profile_version_count": 2, "profile_versions": [
        {"version": 2, "approved": False, "created_at": STAMP},
        {"version": 1, "approved": True, "created_at": STAMP}],
    "artifact_count": 1, "artifacts": [{"application_id": 1, "documentary_version": 1,
        "employer": OFFER["employer"], "title": OFFER["title"], "created_at": STAMP}],
    "simulation_count": 1, "simulations": [{"application_id": 1, "employer": OFFER["employer"],
        "title": OFFER["title"], "status": "simulated_not_sent", "recorded_at": STAMP}],
}


class Repo:
    def __init__(self):
        self.raw = deepcopy(FIXTURE)
        self.reads = 0

    def simulation_status(self):
        return STATUS

    def dashboard_activity(self):
        self.reads += 1
        if isinstance(self.raw, Exception):
            raise self.raw
        return self.raw


class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()
        self.server = HTTPServer(("127.0.0.1", 0), make_dashboard_handler(
            lambda: nullcontext(self.repo), PASSWORD))
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def call(self, path, auth=AUTH, method="GET", body=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request(method, path, body=body, headers={} if auth is None else {"Authorization": auth})
            res = conn.getresponse()
            self.assertEqual(res.getheader("Cache-Control"), "no-store")
            self.assertIn("script-src 'none'", res.getheader("Content-Security-Policy"))
            return res.status, res.read().decode()
        finally:
            conn.close()

    def test_summary_separate_and_preview_has_no_private_navigation(self):
        self.assertEqual(self.call("/dashboard")[0], 200)
        self.assertEqual(self.repo.reads, 0)
        for path in PAGES:
            self.assertIn(f'href="{path}"', self.call("/dashboard")[1])
            self.assertNotIn(path, render_preview(STATUS))
        self.assertEqual(self.repo.reads, 0)

    def test_real_rows_escaped_and_exact_pages(self):
        for path, label in PAGES.items():
            code, page = self.call(path)
            self.assertEqual(code, 200)
            self.assertIn(f'<h1>{label}</h1>', page)
            self.assertIn(f'href="{path}" aria-current="page"', page)
            self.assertIn('Arrêt d’urgence actif', page)
            self.assertIn('&lt;script&gt;fixture&lt;/script&gt;', page)
            self.assertNotIn('<script>', page)
            self.assertNotIn('<form', page)
        self.assertIn('Préparée', self.call('/dashboard/candidatures')[1])
        self.assertIn('Approuvée', self.call('/dashboard/documents')[1])
        self.assertIn('À valider', self.call('/dashboard/documents')[1])
        activity = self.call('/dashboard/activite')[1]
        self.assertIn('Simulée · non envoyée', activity)
        self.assertIn('Non mesurées', activity)

    def test_canonical_routes_cannot_reflect_request_text(self):
        for path in PAGES:
            self.assertEqual(canonical_business_path(path), path)
            self.assertIsNone(canonical_business_path(path + '" onclick="alert(1)'))
            self.assertIsNone(canonical_business_path(path + '%22%3E%3Cscript%3E'))
            self.assertEqual(self.call(path + '%22%3E%3Cscript%3E')[0], 404)
        self.assertEqual(self.repo.reads, 0)

    def test_no_read_for_unauthorized_wrong_path_body_or_write(self):
        for path in PAGES:
            self.assertEqual(self.call(path, auth=None)[0], 401)
            self.assertEqual(self.call(path, method="POST", body="{}")[0], 405)
            self.assertEqual(self.call(path, body="{}")[0], 400)
            for suffix in ('?tenant=other', '?refresh=30', '?page=1', '/'):
                self.assertEqual(self.call(path + suffix)[0], 404)
        self.assertEqual(self.repo.reads, 0)

    def test_invalid_or_unavailable_projection_never_shows_stale_or_zero_counts(self):
        bad = deepcopy(FIXTURE)
        bad["offers"][0]["contact"] = "private"
        for invalid in (bad, dict(FIXTURE, offer_count=99), dict(FIXTURE, artifact_count=True),
                        None, RuntimeError("private error")):
            self.repo.raw = invalid
            code, page = self.call('/dashboard/offres')
            self.assertEqual(code, 503)
            self.assertEqual(page, "État indisponible — aucune action autorisée")
        self.assertEqual(self.call('/dashboard')[0], 200)

    def test_explicit_empty_and_bounded_latest_rows(self):
        self.repo.raw = {key: [] if isinstance(value, list) else 0 for key, value in FIXTURE.items()}
        self.assertIn('Aucune offre enregistrée', self.call('/dashboard/offres')[1])
        self.repo.raw = dict(FIXTURE, offer_count=99, offers=[dict(OFFER, id=i+1) for i in range(25)])
        self.assertIn('25 affiché(s) sur 99', self.call('/dashboard/offres')[1])
        self.repo.raw['offers'].append(OFFER)
        with self.assertRaises(ValueError):
            read_activity(self.repo)

    def test_strict_states_and_dates(self):
        for key, value in [('status', 'sent'), ('channel', 'unknown'), ('created_at', 'invalid'), ('id', True)]:
            with self.subTest(key=key):
                self.repo.raw = deepcopy(FIXTURE)
                self.repo.raw['applications'][0][key] = value
                self.assertEqual(self.call('/dashboard/candidatures')[0], 503)
