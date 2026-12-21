from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
import secrets
import unittest
from unittest.mock import patch

from scripts.mvp_review_dashboard import prepare_mvp_review, render_review_page, build_mvp_review_server
from test_review_batch import ReadRepository, bundle


NOW = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
PASSWORD = secrets.token_urlsafe(32)


def source_input(slug, count, *, senior=False):
    """Only fictitious input. Never used to assert real source approval."""
    provider = "greenhouse"
    source = f"{provider}:global:{slug}"
    rows = [{"id": i + 1, "title": f"{'Senior' if senior else 'Junior'} DevOps Engineer {slug} {i + 1}",
             "absolute_url": f"https://job-boards.greenhouse.io/{slug}/jobs/{i + 1}",
             "content": "Linux Docker", "location": {"name": "Paris"},
             "requisition_id": f"{slug}-{i + 1}"} for i in range(count)]
    def encode(data):
        return json.dumps(data, sort_keys=True).encode()
    catalog = encode({"version": 1, "sources": [{
        "provider": provider, "slug": slug, "employer": "Fictional " + slug,
        "region": "global", "allowed_hosts": ["job-boards.greenhouse.io"],
        "careers_url": "https://example.invalid/careers",
        "board_url": f"https://job-boards.greenhouse.io/{slug}",
        "verified_on": "2026-12-21", "enabled": True,
    }]})
    snapshot = encode({"version": 1, "source": source, "observed_at": "2026-12-21T11:00:00Z",
                       "payload": {"jobs": rows}})
    approval = encode({"version": 1, "source": source, "catalog_sha256": sha256(catalog).hexdigest(),
                       "snapshot_sha256": sha256(snapshot).hexdigest(), "approved_at": "2026-12-21T11:30:00Z",
                       "approved": True, "egress_qualified": True})
    return catalog, snapshot, approval


@contextmanager
def repo_scope(repository):
    yield repository


class MVPReviewTests(unittest.TestCase):
    def setUp(self):
        self.repo = ReadRepository()

    def prepare(self, sources, **kwargs):
        with patch("careerops.review_batch.compose_draft", return_value=bundle()):
            return prepare_mvp_review(self.repo, sources, documentary_version=1, clock=lambda: NOW, **kwargs)

    def test_ten_across_two_sources_no_reservation(self):
        review = self.prepare([source_input("fixture-a", 6), source_input("fixture-b", 6)])
        self.assertEqual(len(review.drafts), 10)
        self.assertEqual(review.batch.summary()["deferred"], 2)
        self.assertEqual(review.batch.summary()["applications_sent"], 0)
        self.assertEqual(self.repo.state["simulated_today"], 0)
        page = render_review_page(review)
        self.assertIn("10/10", page)
        self.assertEqual(page.count("Télécharger le CV PDF"), 10)
        self.assertEqual(page.count("À relire — non envoyée"), 10)
        self.assertIn("Fictional fixture-a", page)
        self.assertIn("Fictional fixture-b", page)
        self.assertIn("Capacité quotidienne restante atteinte : <strong>2</strong>", page)
        for n in range(1, 11):
            self.assertIn(f'download="cv-{n}.pdf"', page)

    def test_shortage_is_visible_and_senior_not_padded(self):
        review = self.prepare([source_input("fixture-a", 3), source_input("fixture-b", 6, senior=True)])
        self.assertEqual(len(review.drafts), 3)
        page = render_review_page(review)
        self.assertIn("3/10", page)
        self.assertIn("Lot incomplet", page)
        self.assertIn("Il manque 7 CV", page)
        self.assertIn("Adéquation au profil à vérifier : <strong>6</strong>", page)
        self.assertNotIn("Senior DevOps", page)

    def test_capacity_shortage_is_explained(self):
        self.repo.state["simulated_today"] = 7
        review = self.prepare([source_input("fixture-a", 10)])
        page = render_review_page(review)
        self.assertEqual(len(review.drafts), 3)
        self.assertIn("Il manque 7 CV", page)
        self.assertIn("Capacité quotidienne restante atteinte : <strong>7</strong>", page)
        self.assertEqual(self.repo.state["simulated_today"], 7)
        self.assertEqual(review.batch.summary()["applications_sent"], 0)

    def test_insufficient_source_count_is_visible(self):
        page = render_review_page(self.prepare([source_input("fixture-a", 2)]))
        self.assertIn("2/10", page)
        self.assertIn("Il manque 8 CV", page)
        self.assertNotIn("Offres sans CV", page)

    def test_bad_approval_and_duplicate_source_refused(self):
        data = source_input("fixture-a", 6)
        with self.assertRaises(PermissionError):
            self.prepare([(data[0], data[1] + b" ", data[2])])
        with self.assertRaises(ValueError):
            self.prepare([data, data])

    def test_stop_and_wrong_profile_refused_before_serving(self):
        source = [source_input("fixture-a", 10)]
        self.repo.state["emergency_stop"] = True
        with self.assertRaises(PermissionError):
            self.prepare(source)
        self.repo.state["emergency_stop"] = False
        with self.assertRaises(PermissionError):
            build_mvp_review_server(lambda: repo_scope(self.repo), source, PASSWORD,
                                    documentary_version=3, clock=lambda: NOW)

    def test_shortlist_exact_identity_over_cap_without_autofill(self):
        sources = [source_input("fixture-a", 8), source_input("fixture-b", 8)]
        # An admissible offer outside the initial top ten can be chosen by a human.
        ids = [("greenhouse:global:fixture-b", "8"), ("greenhouse:global:fixture-a", "2")]
        review = self.prepare(sources, selected_ids=ids)
        self.assertEqual(len(review.drafts), 2)
        self.assertEqual(review.admitted_count, 16)
        self.assertEqual({(item.plan.offer.source, item.plan.offer.external_id) for item in review.drafts}, set(ids))
        self.assertIn("2 offre(s) sélectionnée(s) sur 16", render_review_page(review))
        self.assertIn("2/10", render_review_page(review))

    def test_shortlist_refuses_duplicate_unknown_empty_and_oversized(self):
        sources = [source_input("fixture-a", 10)]
        key = ("greenhouse:global:fixture-a", "1")
        for invalid in ([], [key, key], [key] * 11, [("wrong", "1")], [(key[0], "999")], [key[0]], [(key[0], 1)]):
            with self.subTest(invalid=invalid), self.assertRaises((ValueError, PermissionError)):
                self.prepare(sources, selected_ids=invalid)

    def test_shortlist_does_not_bypass_approval_stop_or_quota(self):
        source = source_input("fixture-a", 4)
        ids = [("greenhouse:global:fixture-a", str(i)) for i in range(1, 5)]
        with self.assertRaises(PermissionError):
            self.prepare([(source[0], source[1] + b" ", source[2])], selected_ids=ids)
        self.repo.state["emergency_stop"] = True
        with self.assertRaises(PermissionError):
            self.prepare([source], selected_ids=ids)
        self.repo.state["emergency_stop"] = False
        self.repo.state["simulated_today"] = 9
        review = self.prepare([source], selected_ids=ids)
        self.assertEqual(len(review.drafts), 1)
        self.assertEqual(self.repo.state["simulated_today"], 9)
        self.assertEqual(review.batch.summary()["applications_sent"], 0)

    def test_shortlist_cannot_force_senior_offer(self):
        review = self.prepare([source_input("fixture-a", 4, senior=True)],
                              selected_ids=[("greenhouse:global:fixture-a", "1")])
        self.assertEqual(len(review.drafts), 0)
        self.assertEqual(review.batch.summary()["review"], 1)

    def test_shortlist_cannot_hide_ambiguous_full_lot(self):
        catalog, snapshot, approval = source_input("fixture-a", 2)
        data = json.loads(snapshot)
        first, second = data["payload"]["jobs"]
        second["title"] = first["title"]
        first["requisition_id"] = second["requisition_id"] = ""
        raw = json.dumps(data).encode()
        proof = json.loads(approval)
        proof["snapshot_sha256"] = sha256(raw).hexdigest()
        with self.assertRaises(PermissionError):
            self.prepare([(catalog, raw, json.dumps(proof).encode())],
                         selected_ids=[("greenhouse:global:fixture-a", "1")])

    def test_shortlist_cannot_hide_canonical_duplicate(self):
        catalog, snapshot, approval = source_input("fixture-a", 2)
        data = json.loads(snapshot)
        first, second = data["payload"]["jobs"]
        second["title"], second["requisition_id"] = first["title"], first["requisition_id"]
        raw = json.dumps(data).encode()
        proof = json.loads(approval)
        proof["snapshot_sha256"] = sha256(raw).hexdigest()
        with self.assertRaises(PermissionError):
            self.prepare([(catalog, raw, json.dumps(proof).encode())],
                         selected_ids=[("greenhouse:global:fixture-a", "2")])

    def test_expired_source_after_generation_refused(self):
        from datetime import timedelta
        times = iter((NOW, NOW + timedelta(hours=25)))
        with patch("careerops.review_batch.compose_draft", return_value=bundle()):
            with self.assertRaises(PermissionError):
                prepare_mvp_review(self.repo, [source_input("fixture-a", 10)],
                                   documentary_version=1, clock=lambda: next(times))


if __name__ == "__main__":
    unittest.main()
