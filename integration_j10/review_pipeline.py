"""Trusted CI harness: after an actual n8n gate, exercise private review.

Only the test harness reads the full fixture profile. n8n still receives
only the six status indicators. No new HTTP route or reader privilege.
"""
from dataclasses import replace
import json

from careerops.discovery import Board, parse_feed
from careerops.review_batch import prepare_review_batch
from test_postgres import db


class FixtureReadRepository:
    def __init__(self, tenant):
        self.tenant_id = tenant

    def approved_profile(self):
        return json.loads(db(f"SELECT careerops.approved_profile('{self.tenant_id}')", runtime=True))

    def simulation_status(self):
        return json.loads(db(f"SELECT careerops.simulation_status('{self.tenant_id}')", runtime=True))

    def _scalar(self, statement, params):
        if statement != "SELECT careerops.approved_cv_document(%s::uuid)" or params != (self.tenant_id,):
            raise AssertionError("Unexpected CI read")
        return json.loads(db(f"SELECT careerops.approved_cv_document('{self.tenant_id}')", runtime=True))


def prove_review_after_gate(test, tenant):
    repo = FixtureReadRepository(tenant)
    board = Board("greenhouse", "fictional-ci", "Fictional employer", ("example.invalid",))
    rows = [
        {"id": i, "title": title, "absolute_url": f"https://example.invalid/job/{i}",
         "content": "<p>Linux Docker Kubernetes CI/CD</p>", "location": {"name": "Paris"},
         "requisition_id": f"REVIEW-{i}"}
        for i, title in ((1, "DevOps junior"), (2, "Cloud junior"), (3, "Senior DevOps"))
    ]
    first, second, senior = parse_feed(board, {"jobs": rows})
    offers = [first, replace(first, source="fixture-alias", external_id="alias"), second, senior]

    def counters():
        return tuple(db(f"SELECT count(*) FROM careerops.{name} WHERE tenant_id='{tenant}'")
                     for name in ("offers", "offer_observations", "applications", "reservations",
                                  "cv_artifacts", "simulation_ledger"))

    before = counters()
    report = prepare_review_batch(repo, offers)
    test.assertEqual(report.summary(), {"result": "REVIEW_ONLY", "offers": 4,
                     "drafts": 1, "review": 1, "duplicate": 1, "deferred": 1,
                     "reservations_created": 0, "applications_sent": 0})
    draft = next(item.bundle for item in report.items if item.bundle is not None)
    test.assertTrue(draft.pdf.startswith(b"%PDF-"))
    test.assertTrue(draft.requires_review)
    test.assertNotIn("unverified", draft.selected_fact_ids)
    test.assertNotIn("PRIVATE-CONTACT-FIXTURE", json.dumps(report.summary()))
    test.assertEqual(counters(), before)
    test.assertEqual(repo.simulation_status()["applications_sent"], 0)
    print("PASS: real n8n gate followed by trusted fixture feed/PDF/message review; no SQL writes or sends",
          flush=True)


def prove_review_blocked(test, tenant):
    repo = FixtureReadRepository(tenant)
    with test.assertRaises(PermissionError):
        prepare_review_batch(repo, [])
