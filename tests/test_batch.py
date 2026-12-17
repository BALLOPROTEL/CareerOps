from dataclasses import replace
import unittest
from unittest.mock import Mock
from careerops.batch import plan_batch
from careerops.discovery import Offer, qualify

PROFILE={"version":1,"data":{"target_roles":["DevOps"],"skills":["Linux","Kubernetes (projet)"],"availability":"2027-09-01"}}
BASE=Offer("greenhouse:global:fictional","0","Fictional Co","Junior DevOps Engineer","https://boards.greenhouse.io/fictional/jobs/0","Linux Kubernetes. Start immediately.","Paris","CDI","REF-0")

class BatchTests(unittest.TestCase):
    def setUp(self):
        self.repo=Mock()
        self.repo.tenant_id="00000000-0000-4000-8000-000000000001"
        self.repo.approved_profile.return_value=PROFILE
        self.repo.simulation_status.return_value={"mode":"simulation","emergency_stop":False,"daily_limit":10,"simulated_today":0,"applications_sent":0}
    def test_twenty_offers_no_send_or_reservation(self):
        offers=[replace(BASE,external_id=str(i),reference=f"REF-{i}") for i in range(20)]
        report=plan_batch(self.repo,offers)
        self.assertEqual(report["planned"],10)
        self.assertEqual(report["applications_sent"],0)
        self.assertEqual(sum(i.decision=="deferred" for i in report["items"]),10)
        self.repo.prepare.assert_not_called()
        self.repo.ingest_offer.assert_not_called()
        self.repo.reserve_simulation.assert_not_called()
    def test_capacity_and_stop(self):
        self.repo.simulation_status.return_value["simulated_today"]=9
        self.assertEqual(plan_batch(self.repo,[BASE])["planned"],1)
        self.repo.simulation_status.return_value["emergency_stop"]=True
        with self.assertRaises(PermissionError): plan_batch(self.repo,[BASE])
    def test_no_approved_profile(self):
        self.repo.approved_profile.return_value=None
        with self.assertRaises(PermissionError): plan_batch(self.repo,[BASE])
    def test_duplicate_reference_and_ambiguous_titles(self):
        same=replace(BASE,source="lever:eu:fictional",external_id="mirror")
        self.assertEqual(plan_batch(self.repo,[BASE,same])["planned"],1)
        a=replace(BASE,reference="")
        b=replace(a,external_id="2")
        self.assertEqual(plan_batch(self.repo,[a,b])["planned"],0)
        self.assertTrue(all(i.reason=="ambiguous_reference" for i in plan_batch(self.repo,[a,b])["items"]))
    def test_source_identity_conflict(self):
        other=replace(BASE,reference="REF-conflict")
        report=plan_batch(self.repo,[BASE,other])
        self.assertEqual(report["planned"],0)
        self.assertTrue(all(i.reason=="source_identity_conflict" for i in report["items"]))
    def test_project_skill_preserved(self):
        self.assertIn("Kubernetes (projet)",qualify(BASE,PROFILE["data"]).matched_skills)
