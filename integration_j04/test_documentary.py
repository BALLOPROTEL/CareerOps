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

    def test_02_artifact_storage(self):
        import hashlib
        # Placeholder bytes test storage only; actual PDF validity is covered in PDF CI.
        content=b"%PDF-1.4 synthetic storage fixture"
        msg="Subject\\nSynthetic message"
        app=int(db(f"SELECT min(id) FROM careerops.applications WHERE tenant_id='{A}'"))
        db(f"SELECT careerops.set_controls('{A}',false,10)")
        def store(ids='["exp1"]',message=msg,fail=False):
            return db(f"SELECT careerops.store_cv_artifacts('{A}',{app},1,1,{quote(ids)}::jsonb,decode('{content.hex()}','hex'),{quote(message)})",runtime=True,fail=fail)
        result=json.loads(store())
        self.assertEqual(result["cv_sha256"],hashlib.sha256(content).hexdigest())
        self.assertEqual(result["message_sha256"],hashlib.sha256(msg.encode()).hexdigest())
        self.assertTrue(result["requires_review"])
        self.assertEqual(result["applications_sent"],0)
        self.assertEqual(json.loads(store()),result)
        self.assertIn("artifact retry conflict",store(message="Different",fail=True))
        self.assertIn("unapproved or duplicate selected fact",store(ids='["unverified"]',fail=True))
        self.assertIn("permission denied",db("SELECT * FROM careerops.cv_artifacts",runtime=True,fail=True))
        self.assertEqual(db(f"SELECT count(*) FROM careerops.cv_artifacts WHERE tenant_id='{A}'"),"1")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'"),"10")
        db(f"SELECT careerops.set_controls('{A}',true,10)")
        self.assertIn("simulation disabled",store(fail=True))
        print("PASS: durable review artifacts, verified hashes, idempotency, private access, stop and unchanged quota",flush=True)
