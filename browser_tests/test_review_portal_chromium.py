"""Exercise real browser forms: no employers, no VPS, synthetic profile only."""
from hashlib import sha256
from threading import Thread
import unittest
from playwright.sync_api import sync_playwright
from careerops.review_portal import build_portal_server
import test_review_portal as fixtures


class ReviewPortalBrowserTests(unittest.TestCase):
    def test_operator_forms_and_ten_pdfs_in_chromium(self):
        fixture = fixtures.PortalTests()
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        with build_portal_server(fixture.portal, fixtures.PASSWORD, port=0) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            origin = f"http://127.0.0.1:{server.server_port}"
            posts = []
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch()
                    try:
                        context = browser.new_context(http_credentials={"username":"operator","password":fixtures.PASSWORD}, accept_downloads=True)
                        # All network requests remain on the synthetic local server.
                        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
                        page = context.new_page()
                        page.on("request", lambda request: posts.append(request.all_headers().get("origin")) if request.method == "POST" else None)
                        self.assertEqual(page.goto(origin+"/dashboard/offres").status,200)
                        page.get_by_role("button",name="Rechercher / actualiser les offres").click()
                        page.wait_for_url("**/dashboard/offres?notice=refresh")
                        self.assertTrue(fixture.inbox.requested)
                        page.get_by_role("button",name="Approuver ces instantanés pour revue").click()
                        page.wait_for_url("**/dashboard/offres?notice=approved")
                        choices=page.get_by_role("checkbox")
                        self.assertEqual(choices.count(),10)
                        for i in range(10): choices.nth(i).check()
                        page.get_by_role("button",name="Générer les CV sélectionnés").click()
                        page.wait_for_url("**/dashboard/documents?notice=generated")
                        pdf_links=page.get_by_role("link",name="PDF",exact=True)
                        self.assertEqual(pdf_links.count(),10)
                        hashes=set()
                        for i in range(10):
                            with page.expect_download() as downloaded: pdf_links.nth(i).click()
                            raw=downloaded.value.path().read_bytes()
                            self.assertTrue(raw.startswith(b"%PDF-"))
                            hashes.add(sha256(raw).hexdigest())
                        self.assertEqual(len(hashes),10)
                        page.get_by_role("button",name="Valider le CV").first.click()
                        page.wait_for_url("**/dashboard/documents?notice=validated")
                        self.assertEqual(posts,[origin]*4)
                        stats=fixture.vault.statistics("2026-12-26")
                        self.assertEqual((stats["drafts"],stats["approved"],stats["sent"]),(10,1,0))
                        self.assertEqual(fixture.repo.state["applications_sent"],0)
                    finally:
                        browser.close()
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
