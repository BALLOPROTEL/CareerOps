import json
from pathlib import Path
import unittest
from test_postgres import A,B,db,quote

class DocumentarySQLTests(unittest.TestCase):
    def test_01_draft_and_approval(self):
        raw=json.loads(Path("fixtures/cv.synthetic.json").read_text())
        raw["approved"]=False
        p=quote(json.dumps(raw))+"::jsonb"
        self.assertIn("permission denied",db(f"SELECT careerops.put_cv_document('{A}',{p})",runtime=True,fail=True))
        self.assertEqual(db(f"SELECT careerops.put_cv_document('{A}',{p})"),"1")
        self.assertEqual(db(f"SELECT careerops.approved_cv_document('{A}')",runtime=True),"")
        self.assertIn("permission denied",db(f"SELECT careerops.approve_cv_document('{A}',1)",runtime=True,fail=True))
        db(f"SELECT careerops.approve_cv_document('{A}',1)")
        approved=json.loads(db(f"SELECT careerops.approved_cv_document('{A}')",runtime=True))
        self.assertTrue(approved["approved"])
        self.assertEqual(approved["name"],raw["name"])
        self.assertEqual(db(f"SELECT careerops.approved_cv_document('{B}')",runtime=True),"")
        self.assertIn("permission denied",db("SELECT * FROM careerops.cv_documents",runtime=True,fail=True))
        self.assertIn("document version mismatch",db(f"SELECT careerops.put_cv_document('{A}',{p})",fail=True))
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'"),"10")
        print("PASS: private documentary draft approval, restricted access, immutable version, existing quota",flush=True)
