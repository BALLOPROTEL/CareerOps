"""Migration 002 tests on the disposable J02 database after migration 001 tests."""
import json
import unittest
from test_postgres import A,B,db,quote,ingest
from careerops.domain import offer_key

def observe(t,ref="j03-1",external="j03-1",version=1,score=80,description="Synthetic",url="https://boards.greenhouse.io/fictional/jobs/1",fail=False,title="junior devops"):
    key=offer_key(t,"fictional co",title,ref)
    vals=[t,key,"fictional co",title,ref,"fixture:j03",external]
    sql="SELECT careerops.observe_offer("+",".join(map(quote,vals))+f",{version},"+",".join(map(quote,[url,description,"Paris","CDI"]))+f",{score},'priority',"+quote(json.dumps(["target_role"]))+"::jsonb,"+quote(json.dumps(["Linux"]))+"::jsonb)"
    return db(sql,runtime=True,fail=fail)

class ObservationTests(unittest.TestCase):
    def test_01_existing_data_and_schema(self):
        self.assertEqual(db("SELECT array_agg(version ORDER BY version)::text FROM careerops.schema_migrations"),"{1,2}")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'"),"10")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.profiles WHERE tenant_id='{A}' AND approved"),"1")
    def test_02_atomic_observation_and_refresh(self):
        before=db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'")
        first=observe(A)
        self.assertEqual(first,observe(A,description="Updated synthetic",score=90))
        self.assertEqual(db(f"SELECT description||':'||score FROM careerops.offer_observations WHERE tenant_id='{A}' AND external_id='j03-1'"),"Updated synthetic:90")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'"),before)
        self.assertNotEqual(first,observe(B))
    def test_03_rollback_and_access(self):
        count=db(f"SELECT count(*) FROM careerops.offers WHERE tenant_id='{A}'")
        self.assertIn("check constraint",observe(A,ref="badscore",external="badscore",score=101,fail=True))
        self.assertEqual(db(f"SELECT count(*) FROM careerops.offers WHERE tenant_id='{A}'"),count)
        self.assertIn("latest approved profile required",observe(A,ref="badprofile",external="badprofile",version=2,fail=True))
        self.assertIn("invalid job URL",observe(A,ref="badurl",external="badurl",url="http://example.invalid",fail=True))
        self.assertIn("permission denied",db("SELECT * FROM careerops.offer_observations",runtime=True,fail=True))
        self.assertIn("source identity conflict",observe(A,ref="different",fail=True))
        print("PASS: enriched observations, atomic rollback, existing quota and restricted access",flush=True)

    def test_04_historical_reference_less_conflict(self):
        # Distinct unreferenced titles may be two different openings.
        first=observe(B,ref="",external="no-ref-1",title="junior cloud")
        self.assertEqual(first,observe(B,ref="",external="no-ref-1",title="junior cloud"))
        self.assertIn("ambiguous reference-less identity",observe(B,ref="",external="no-ref-2",fail=True,title="junior cloud"))
