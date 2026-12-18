"""Private dashboard browser smoke: real Chromium, synthetic loopback only."""
from contextlib import nullcontext
from http.server import HTTPServer
from threading import Thread
import unittest

from playwright.sync_api import sync_playwright
from careerops.dashboard_web import make_dashboard_handler

PASSWORD = "fixture_" + "x" * 40


class DashboardBrowserTests(unittest.TestCase):
    def test_authenticated_desktop_and_mobile_render(self):
        class Repo:
            def simulation_status(self):
                return {"mode": "simulation", "quota_day": "2026-12-18",
                        "daily_limit": 10, "simulated_today": 0,
                        "emergency_stop": True, "applications_sent": 0}
        server = HTTPServer(("127.0.0.1", 0), make_dashboard_handler(
            lambda: nullcontext(Repo()), PASSWORD))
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
                        self.assertEqual(errors, [])
                        self.assertEqual(page.locator("script,form,iframe").count(), 0)
                    finally:
                        context.close()
            finally:
                browser.close()
        print("PASS: authenticated dashboard Chromium desktop/mobile, CSP, no horizontal overflow")
