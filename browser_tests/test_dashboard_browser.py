"""Private dashboard browser smoke: real Chromium, synthetic loopback only."""
from contextlib import nullcontext
from http.server import HTTPServer
from threading import Thread
import unittest

from playwright.sync_api import expect, sync_playwright
from careerops.dashboard_web import make_dashboard_handler

PASSWORD = "fixture_" + "x" * 40


class DashboardBrowserTests(unittest.TestCase):
    def test_authenticated_desktop_and_mobile_render(self):
        class Repo:
            reserved = 0

            def simulation_status(self):
                return {"mode": "simulation", "quota_day": "2026-12-18",
                        "daily_limit": 10, "simulated_today": self.reserved,
                        "emergency_stop": True, "applications_sent": 0}
            def dashboard_activity(self):
                stamp = "2026-12-19T00:00:00Z"
                return {"offer_count": 1, "offers": [{"id": 1, "employer": "Fictional employer",
                         "title": "DevOps " + "x" * 180, "created_at": stamp}],
                        "application_count": 0, "applications": [],
                        "profile_version_count": 1, "profile_versions": [
                            {"version": 3, "approved": True, "created_at": stamp}],
                        "artifact_count": 0, "artifacts": [], "simulation_count": 0, "simulations": []}
        repo = Repo()
        server = HTTPServer(("127.0.0.1", 0), make_dashboard_handler(
            lambda: nullcontext(repo), PASSWORD))
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/dashboard"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                for width, height in ((1280, 900), (390, 844)):
                    repo.reserved = 0
                    context = browser.new_context(
                        viewport={"width": width, "height": height},
                        http_credentials={"username": "operator", "password": PASSWORD})
                    try:
                        page = context.new_page()
                        errors = []
                        page.on("pageerror", lambda exc: errors.append(str(exc)))
                        response = page.goto(url)
                        self.assertEqual(response.status, 200)
                        self.assertEqual(page.locator("h1").inner_text(), "Dashboard de pilotage")
                        self.assertEqual(page.locator('[data-metric="remaining"]').inner_text(), "10")
                        self.assertTrue(page.get_by_text("Arrêt d’urgence actif").is_visible())
                        self.assertTrue(page.locator("body").evaluate(
                            "(el) => el.scrollWidth <= window.innerWidth"))
                        # Confirms CSP allowed exact inline stylesheet.
                        self.assertEqual(page.locator("body").evaluate(
                            "(el) => getComputedStyle(el).backgroundColor"), "rgb(244, 246, 248)")
                        self.assertTrue(page.get_by_text("Dernière lecture réussie").is_visible())
                        self.assertEqual(page.locator('meta[http-equiv="refresh"]').count(), 0)
                        page.get_by_role("link", name="Actualiser", exact=True).click()
                        self.assertEqual(page.url, url)
                        page.get_by_role("link", name="Actualiser toutes les 30 s").click()
                        self.assertEqual(page.url, url + "?refresh=30")
                        self.assertEqual(page.locator('meta[http-equiv="refresh"]').get_attribute("content"), "30")
                        if width == 1280:
                            with page.expect_response(
                                lambda r: r.url == url + "?refresh=30" and r.status == 200,
                                timeout=40000,
                            ):
                                repo.reserved = 3
                            expect(page.locator('[data-metric="remaining"]')).to_have_text("7")
                            self.assertTrue(page.get_by_text("Arrêt d’urgence actif").is_visible())
                        page.get_by_role("link", name="Arrêter l’actualisation auto").click()
                        self.assertEqual(page.url, url)
                        self.assertEqual(page.locator('meta[http-equiv="refresh"]').count(), 0)
                        for label, route in (("Offres", "offres"), ("Candidatures", "candidatures"),
                                             ("Documents", "documents"), ("Activité", "activite")):
                            page.get_by_role("link", name=label, exact=True).click()
                            self.assertEqual(page.url, url + "/" + route)
                            expect(page.locator("h1")).to_have_text(label)
                            self.assertTrue(page.get_by_text("Arrêt d’urgence actif", exact=False).is_visible())
                            self.assertTrue(page.locator("body").evaluate(
                                "(el) => el.scrollWidth <= window.innerWidth"))
                        page.get_by_role("link", name="Vue d’ensemble").click()
                        self.assertEqual(page.url, url)
                        self.assertEqual(errors, [])
                        self.assertEqual(page.locator("script,form,iframe").count(), 0)
                    finally:
                        context.close()
            finally:
                browser.close()
        print("PASS: authenticated dashboard Chromium desktop/mobile, CSP, no horizontal overflow")

