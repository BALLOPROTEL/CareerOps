from copy import deepcopy
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from careerops.cv_bundle import DraftBundle
from careerops.cv_message import ApplicationDraft
from careerops.discovery import Offer
from careerops.review_batch import prepare_review_batch


PROFILE = {"version": 1, "data": {"target_roles": ["DevOps"], "skills": ["Linux"],
                                      "availability": "2027-09-01"}}
STATE = {"mode": "simulation", "quota_day": "2026-12-20", "emergency_stop": False,
         "daily_limit": 10, "simulated_today": 0, "applications_sent": 0}
OFFER = Offer("fixture", "1", "Fictional Co", "Junior DevOps Engineer",
              "https://example.invalid/job", "Linux Docker", "Paris", "CDI", "REF-1")


class ReadRepository:
    tenant_id = "00000000-0000-4000-8000-000000000012"

    def __init__(self):
        self.state = deepcopy(STATE)
        self.profile = deepcopy(PROFILE)
        self.document = json.loads(Path("fixtures/cv.synthetic.json").read_text())

    def simulation_status(self):
        return deepcopy(self.state)

    def approved_profile(self):
        return deepcopy(self.profile)

    def _scalar(self, statement, params):
        if statement != "SELECT careerops.approved_cv_document(%s::uuid)" or params != (self.tenant_id,):
            raise AssertionError("Unexpected repository call")
        return deepcopy(self.document)


def bundle():
    pdf = b"%PDF-1.4 fixture"
    message = ApplicationDraft("Fixture subject", "Fixture body", ("exp1",))
    return DraftBundle(1, 1, ("exp1",), (), pdf, message,
                       sha256(pdf).hexdigest(),
                       sha256((message.subject + "\n" + message.body).encode()).hexdigest())


class ReviewBatchTests(unittest.TestCase):
    def setUp(self):
        self.repo = ReadRepository()

    def test_capacity_duplicates_and_review_no_private_data_in_summary(self):
        self.repo.state["simulated_today"] = 9
        offers = [
            OFFER,
            replace(OFFER, source="other", external_id="2"),
            replace(OFFER, external_id="3", reference="REF-3"),
            replace(OFFER, external_id="4", title="Senior DevOps", reference="REF-4"),
        ]
        with patch("careerops.review_batch.compose_draft", return_value=bundle()) as render:
            result = prepare_review_batch(self.repo, offers)
        render.assert_called_once()
        self.assertEqual(result.summary(), {"result": "REVIEW_ONLY", "offers": 4,
                         "drafts": 1, "review": 1, "duplicate": 1, "deferred": 1,
                         "reservations_created": 0, "applications_sent": 0})
        self.assertNotIn("Fixture body", repr(result))
        self.assertNotIn("example.invalid", json.dumps(result.summary()))
        self.assertEqual(self.repo.state["simulated_today"], 9)

    def test_gate_refuses_stop_quota_live_invalid_type_and_nonzero_sent(self):
        for change in ({"emergency_stop": True}, {"simulated_today": 10},
                       {"mode": "live"}, {"applications_sent": 1},
                       {"applications_sent": False}, {"daily_limit": True},
                       {"emergency_stop": "false"}):
            with self.subTest(change=change):
                self.repo.state = {**STATE, **change}
                with patch("careerops.review_batch.compose_draft") as render:
                    with self.assertRaises((PermissionError, ValueError)):
                        prepare_review_batch(self.repo, [OFFER])
                    render.assert_not_called()

    def test_state_changes_mid_render_discard_result(self):
        for change in ({"emergency_stop": True}, {"simulated_today": 1},
                       {"quota_day": "2026-12-21"}):
            self.repo.state = deepcopy(STATE)
            def render(*args):
                self.repo.state.update(change)
                return bundle()
            with patch("careerops.review_batch.compose_draft", side_effect=render):
                with self.assertRaises(PermissionError):
                    prepare_review_batch(self.repo, [OFFER])

    def test_profile_changes_mid_render_discard_result(self):
        for name in ("profile", "document"):
            self.repo = ReadRepository()
            def render(*args):
                getattr(self.repo, name)["version"] = 2
                return bundle()
            with patch("careerops.review_batch.compose_draft", side_effect=render):
                with self.assertRaises(PermissionError):
                    prepare_review_batch(self.repo, [OFFER])

    def test_unapproved_or_changed_artifacts_refused(self):
        for invalid in (
            replace(bundle(), selected_fact_ids=("unverified",)),
            replace(bundle(), cv_sha256="wrong"),
            replace(bundle(), requires_review=False),
            replace(bundle(), applications_sent=1),
            replace(bundle(), documentary_version=2),
            replace(bundle(), message=replace(bundle().message, evidence_ids=("other",))),
        ):
            with self.subTest(invalid=invalid.cv_sha256):
                with patch("careerops.review_batch.compose_draft", return_value=invalid):
                    with self.assertRaises(ValueError):
                        prepare_review_batch(self.repo, [OFFER])

    def test_ambiguous_offers_require_review_without_render(self):
        offers = [replace(OFFER, reference=""),
                  replace(OFFER, reference="", source="other", external_id="2")]
        with patch("careerops.review_batch.compose_draft") as render:
            report = prepare_review_batch(self.repo, offers)
        self.assertEqual(report.summary()["review"], 2)
        render.assert_not_called()

    def test_missing_approval_and_input_bounds(self):
        self.repo.document["approved"] = False
        with self.assertRaises(PermissionError):
            prepare_review_batch(self.repo, [OFFER])
        for malformed in ([OFFER] * 501, [{}], None):
            with self.assertRaises(ValueError):
                prepare_review_batch(self.repo, malformed)
