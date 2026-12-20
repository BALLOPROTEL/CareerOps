"""Trusted CI harness: after an actual n8n gate, exercise private review.

The test harness uses a dedicated synthetic TLS LOGIN in disposable CI only.
The ephemeral endpoint returns aggregate counts, never private documents.
No production credential or reader privilege expansion.
"""
from dataclasses import replace
from http.client import HTTPResponse
from http.server import HTTPServer
import json
import os
import socket
import ssl

from careerops.discovery import Board, parse_feed
from careerops.review_batch import prepare_review_batch
from careerops.review_http import REVIEW_PATH, make_review_handler
from test_postgres import db


def fixture_offers():
    board = Board("greenhouse", "fictional-ci", "Fictional employer", ("example.invalid",))
    rows = [
        {"id": i, "title": title, "absolute_url": f"https://example.invalid/job/{i}",
         "content": "<p>Linux Docker Kubernetes CI/CD</p>", "location": {"name": "Paris"},
         "requisition_id": f"REVIEW-{i}"}
        for i, title in ((1, "DevOps junior"), (2, "Cloud junior"), (3, "Senior DevOps"))
    ]
    first, second, senior = parse_feed(board, {"jobs": rows})
    return (first, replace(first, source="fixture-alias", external_id="alias"), second, senior)


def counters(tenant):
    return tuple(db(f"SELECT count(*) FROM careerops.{name} WHERE tenant_id='{tenant}'")
                 for name in ("offers", "offer_observations", "applications", "reservations",
                              "cv_artifacts", "simulation_ledger"))


EXPECTED = {"result": "REVIEW_ONLY", "offers": 4, "drafts": 1, "review": 1,
            "duplicate": 1, "deferred": 1, "reservations_created": 0, "applications_sent": 0}


def prove_review_after_gate(test, tenant, repository_scope):
    before = counters(tenant)
    with repository_scope() as repo:
        report = prepare_review_batch(repo, fixture_offers())
        test.assertEqual(repo.simulation_status()["applications_sent"], 0)
    test.assertEqual(report.summary(), EXPECTED)
    draft = next(item.bundle for item in report.items if item.bundle is not None)
    test.assertTrue(draft.pdf.startswith(b"%PDF-"))
    test.assertTrue(draft.requires_review)
    test.assertNotIn("unverified", draft.selected_fact_ids)
    test.assertNotIn("PRIVATE-CONTACT-FIXTURE", json.dumps(report.summary()))
    test.assertEqual(counters(tenant), before)
    print("PASS: real n8n gate followed by trusted fixture feed/PDF/message review; no SQL writes or sends",
          flush=True)


def prove_review_blocked(test, repository_scope):
    with repository_scope() as repo, test.assertRaises(PermissionError):
        prepare_review_batch(repo, [])


def build_fixture_review_server(repository_scope, token, address, cert, key, observed):
    """Single worker HTTPS listener in the disposable CI network ONLY."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("COMPOSE_PROJECT_NAME") != "careerops-j02-ci":
        raise RuntimeError("Disposable CI only")

    base = make_review_handler(repository_scope, fixture_offers(), token)

    class ObservedHandler(base):
        def _json(self, code, payload):
            observed.append((code, payload))
            super()._json(code, payload)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)

    class FixtureServer(HTTPServer):
        request_queue_size = 4

        def get_request(self):
            raw, peer = super().get_request()
            raw.settimeout(5)
            try:
                return context.wrap_socket(raw, server_side=True), peer
            except BaseException:
                raw.close()
                raise

        def handle_error(self, request, peer):
            pass

    return FixtureServer((address, 0), ObservedHandler)


def direct_review_request(address, port, host, ca, token):
    """Independent verified TLS request, without a status-observation shortcut."""
    context = ssl.create_default_context(cafile=str(ca))
    with socket.create_connection((address, port), timeout=5) as raw:
        with context.wrap_socket(raw, server_hostname=host) as secure:
            request = (f"POST {REVIEW_PATH} HTTP/1.1\r\nHost: {host}\r\n"
                       f"Authorization: Bearer {token}\r\nContent-Length: 0\r\n"
                       "Connection: close\r\n\r\n")
            secure.sendall(request.encode("ascii"))
            response = HTTPResponse(secure)
            response.begin()
            try:
                return response.status, json.loads(response.read(4096))
            finally:
                response.close()
