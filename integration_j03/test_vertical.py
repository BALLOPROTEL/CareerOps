"""CI-only vertical proof: fixture feed -> approved profile -> observation -> reservation."""
import json
import unittest
from uuid import uuid5,NAMESPACE_URL
from test_postgres import db,quote
from careerops.batch import plan_batch
from careerops.discovery import Board,parse_feed

T="00000000-0000-4000-8000-000000000003"

class SQLFixtureRepository:
    tenant_id=T
    def approved_profile(self):
        return json.loads(db(f"SELECT careerops.approved_profile('{T}')",runtime=True))
    def simulation_status(self):
        return json.loads(db(f"SELECT careerops.simulation_status('{T}')",runtime=True))

class VerticalTests(unittest.TestCase):
    def test_twenty_offers_ten_real_db_simulations(self):
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{T}')")
        payload=json.dumps({"target_roles":["DevOps"],"skills":["Linux","Git","CI/CD"],"availability":"2027-09-01"})
        self.assertEqual(db(f"SELECT careerops.put_profile('{T}',{quote(payload)}::jsonb)",runtime=True),"1")
        db(f"SELECT careerops.approve_profile('{T}',1)")
        db(f"SELECT careerops.set_controls('{T}',false,10)")
        board=Board("greenhouse","fictional","Fictional Batch",("boards.greenhouse.io",))
        rows=[{"id":i,"title":"Junior DevOps Engineer CDI","absolute_url":f"https://boards.greenhouse.io/fictional/jobs/{i}","location":{"name":"Paris"},"content":"Linux Git CI/CD. Start immediately.","requisition_id":f"BATCH-{i}"} for i in range(20)]
        offers=parse_feed(board,{"jobs":rows})
        repo=SQLFixtureRepository()
        report=plan_batch(repo,offers)
        self.assertEqual(report["planned"],10)
        for item in report["items"]:
            o,q=item.offer,item.qualification
            # All observations are synthetic, use normalized strings as adapter does.
            from careerops.domain import _normalise
            vals=[T,o.canonical_key(T),_normalise(o.employer),_normalise(o.title),_normalise(o.reference),o.source,o.external_id]
            sql="SELECT careerops.observe_offer("+",".join(map(quote,vals))+",1,"+",".join(map(quote,[o.url,o.description,o.location,o.contract]))+f",{q.score},"+quote(q.decision)+","+quote(json.dumps(q.reasons))+"::jsonb,"+quote(json.dumps(q.matched_skills))+"::jsonb)"
            oid=int(db(sql,runtime=True))
            if item.decision=="planned_simulation":
                app=int(db(f"SELECT careerops.prepare_application('{T}',{oid},1,'portal')",runtime=True))
                req=uuid5(NAMESPACE_URL,o.source+":"+o.external_id)
                self.assertEqual(db(f"SELECT careerops.reserve_simulation('{T}',{app},'{req}')",runtime=True),"simulated")
                self.assertEqual(db(f"SELECT careerops.reserve_simulation('{T}',{app},'{req}')",runtime=True),"already_simulated")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.offer_observations WHERE tenant_id='{T}'"),"20")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.applications WHERE tenant_id='{T}'"),"10")
        self.assertEqual(repo.simulation_status()["simulated_today"],10)
        self.assertEqual(repo.simulation_status()["applications_sent"],0)
        self.assertEqual(plan_batch(repo,offers)["planned"],0)
        db(f"SELECT careerops.set_controls('{T}',true,10)")
        with self.assertRaises(PermissionError): plan_batch(repo,offers)
        print("PASS: 20 fixture offers persisted, 10 atomic simulations, zero sends, retry and stop verified",flush=True)
