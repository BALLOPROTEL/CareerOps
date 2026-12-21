"""Real PDF + private HTTP review proof (synthetic profiles/feeds only)."""
from base64 import b64encode
from hashlib import sha256
from http.client import HTTPConnection
from threading import Thread
import unittest

from scripts.mvp_review_dashboard import PATH, build_mvp_review_server
from test_mvp_review_dashboard import NOW, PASSWORD, repo_scope, source_input
from test_review_batch import ReadRepository


class MVPRealReview(unittest.TestCase):
    def test_ten_real_pdfs_private_dashboard_zero_send(self):
        repo = ReadRepository()
        sources = [source_input("fixture-a", 6), source_input("fixture-b", 6)]
        selected = [(f"greenhouse:global:{slug}", str(i))
                    for slug in ("fixture-a", "fixture-b") for i in range(2, 7)]
        with build_mvp_review_server(lambda: repo_scope(repo), sources, PASSWORD,
                                     selected_ids=selected, documentary_version=1, clock=lambda: NOW) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            port = server.server_port
            auth = {"Authorization": "Basic " + b64encode(("operator:" + PASSWORD).encode()).decode()}

            def request(path, *, headers=None, method="GET"):
                conn = HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    conn.request(method, path, headers=headers or {})
                    response = conn.getresponse()
                    return response.status, dict(response.getheaders()), response.read()
                finally:
                    conn.close()

            try:
                self.assertEqual(request(PATH)[0], 401)
                self.assertEqual(request(PATH + "/cv/1")[0], 401)
                self.assertEqual(request(PATH, headers={**auth, "Host": "example.invalid"})[0], 400)
                self.assertEqual(request(PATH, headers=auth, method="POST")[0], 405)
                status, headers, body = request(PATH, headers=auth)
                self.assertEqual(status, 200)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertIn("10/10", body.decode())
                self.assertIn("10 offre(s) sélectionnée(s) sur 12", body.decode())
                self.assertNotIn("Junior DevOps Engineer fixture-a 1<br>", body.decode())
                self.assertNotIn("Junior DevOps Engineer fixture-b 1<br>", body.decode())
                self.assertIn("Junior DevOps Engineer fixture-b 6<br>", body.decode())
                self.assertEqual(body.decode().count("Télécharger le CV PDF"), 10)
                digests = set()
                for n in range(1, 11):
                    status, headers, pdf = request(f"{PATH}/cv/{n}", headers=auth)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers["Content-Type"], "application/pdf")
                    self.assertEqual(headers["Content-Disposition"], "attachment")
                    self.assertEqual(headers["Cache-Control"], "no-store")
                    self.assertTrue(pdf.startswith(b"%PDF-"))
                    self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
                    digests.add(sha256(pdf).hexdigest())
                self.assertEqual(len(digests), 10)
                for bad in (PATH + "/cv/11", PATH + "/cv/01", PATH + "/cv/1?x=1",
                            PATH + "/cv/1%0d%0aX-Injected:attacker", "/dashboard"):
                    status, headers, body = request(bad, headers=auth)
                    self.assertEqual(status, 404)
                    self.assertNotIn("Content-Disposition", headers)
                    self.assertNotIn("X-Injected", headers)
                    self.assertNotIn(b"attacker", body)
            finally:
                server.shutdown()
                worker.join(timeout=5)
        self.assertEqual(repo.state["simulated_today"], 0)
        self.assertEqual(repo.state["applications_sent"], 0)


if __name__ == "__main__":
    unittest.main()
