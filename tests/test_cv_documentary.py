from dataclasses import replace
from pathlib import Path
import json
import unittest
from unittest.mock import Mock
from careerops.cv_document import load_document
from careerops.cv_store import draft_payload,approved_document
from careerops.cv_message import make_message, message_evidence

F=Path(__file__).resolve().parents[1]/"fixtures"/"cv.synthetic.json"

class DocumentaryTests(unittest.TestCase):
    def setUp(self):
        self.p=load_document(F.read_text())
    def test_draft_only(self):
        raw=draft_payload(replace(self.p,approved=False))
        self.assertFalse(load_document(raw).approved)
        with self.assertRaises(PermissionError): draft_payload(self.p)
    def test_read_approved(self):
        repo=Mock()
        repo.tenant_id="00000000-0000-4000-8000-000000000001"
        repo._scalar.return_value=json.loads(F.read_text())
        self.assertEqual(approved_document(repo),self.p)
        repo._scalar.return_value=None
        with self.assertRaises(PermissionError): approved_document(repo)
    def test_personal_message(self):
        s=self.p.select(["Kubernetes","Linux"],limit=6)
        a=make_message(self.p,s,employer="Alpha fictive",title="DevOps junior",reference="TEST-1")
        self.assertIn("Alpha fictive",a.body)
        self.assertIn("TEST-1",a.subject)
        self.assertTrue(a.requires_review)
        self.assertEqual(a.applications_sent,0)
        for fid in a.evidence_ids:
            self.assertIn(message_evidence(next(f for f in s.facts if f.id==fid)),a.body)
        self.assertNotIn("Certification AWS",a.body)
        with self.assertRaises(ValueError): make_message(self.p,s,employer="Alpha\nBcc: other",title="DevOps")
        with self.assertRaises(PermissionError): make_message(replace(self.p,approved=False),s,employer="Alpha",title="DevOps")
