"""Trusted CI harness: after an actual n8n gate, exercise private review.

The test harness uses a dedicated synthetic TLS LOGIN in disposable CI only.
The ephemeral endpoint returns aggregate counts, never private documents.
No production credential or reader privilege expansion.
"""
from dataclasses import replace
from hashlib import sha256
from http.client import HTTPResponse
import json
import os
import socket
import ssl
from unittest.mock import patch

from careerops.discovery import Board, parse_feed
from careerops.review_batch import prepare_review_batch
from careerops.review_http import REVIEW_PATH, make_snapshot_review_handler
from careerops.review_service import build_https_snapshot_review
from careerops.review_sources import load_review_snapshot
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


def fixture_snapshot(now):
    # Synthetic feed bytes and exact authorized Board. No network acquisition.
    board = Board("greenhouse", "fictional-ci", "Fictional employer", ("boards.greenhouse.io",))
    rows = [
        {"id": i, "title": title, "absolute_url": f"https://boards.greenhouse.io/fictional-ci/jobs/{i}",
         "content": "<p>Linux Docker Kubernetes CI/CD</p>", "location": {"name": "Paris"},
         "requisition_id": reference}
        for i, title, reference in ((1, "DevOps junior", "REVIEW-1"),
                                    (4, "DevOps junior", "REVIEW-1"),
                                    (2, "Cloud junior", "REVIEW-2"),
                                    (3, "Senior DevOps", "REVIEW-3"))
    ]
    raw = json.dumps({"version": 1, "source": board.source,
                      "observed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "payload": {"jobs": rows}}).encode("utf-8")
    return load_review_snapshot(raw, expected_sha256=sha256(raw).hexdigest(),
                                approved_boards=(board,), now=now)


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


def build_fixture_review_server(repository_scope, token, address, cert, key, observed, *, clock):
    """Actual private review TLS listener in the disposable CI network ONLY."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("COMPOSE_PROJECT_NAME") != "careerops-j02-ci":
        raise RuntimeError("Disposable CI only")

    def observe_handler(scope, snapshot, secret, *, clock):
        base = make_snapshot_review_handler(scope, snapshot, secret, clock=clock)

        class ObservedHandler(base):
            def _json(self, code, payload):
                observed.append((code, payload))
                super()._json(code, payload)

        return ObservedHandler

    with patch("careerops.review_service.make_snapshot_review_handler", side_effect=observe_handler):
        return build_https_snapshot_review(repository_scope, fixture_snapshot(clock()), token,
                                           address=address, cert_file=cert, key_file=key, clock=clock)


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
