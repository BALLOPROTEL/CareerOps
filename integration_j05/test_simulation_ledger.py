import json
import unittest
from test_postgres import A,B,db,quote

class SimulationLedgerSQLTests(unittest.TestCase):
    def test_record_existing_reservation_and_artifact(self):
        # J02-J04 synthetic fixtures are present in this disposable database only.
        app=int(db(f"SELECT min(application_id) FROM careerops.reservations WHERE tenant_id='{A}'"))
        req=db(f"SELECT request_id FROM careerops.reservations WHERE tenant_id='{A}' AND application_id={app}")
        db(f"SELECT careerops.set_controls('{A}',false,10)")
        if db(f"SELECT count(*) FROM careerops.cv_artifacts WHERE tenant_id='{A}' AND application_id={app}")=="0":
            raw=b"%PDF-1.4 synthetic ledger storage fixture"
            db(f"SELECT careerops.store_cv_artifacts('{A}',{app},1,1,'[\"exp1\"]'::jsonb,decode('{raw.hex()}','hex'),'Synthetic ledger message')",runtime=True)
        cmd=f"SELECT careerops.record_simulated_delivery('{A}',{app},'{req}',1)"
        first=json.loads(db(cmd,runtime=True))
        self.assertEqual(first["status"],"SIMULATED_NOT_SENT")
        self.assertEqual(first["applications_sent"],0)
        self.assertEqual(json.loads(db(cmd,runtime=True)),first)
        self.assertEqual(db(f"SELECT count(*) FROM careerops.simulation_ledger WHERE tenant_id='{A}'"),"1")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'"),"10")
        self.assertIn("matching simulated reservation required",db(f"SELECT careerops.record_simulated_delivery('{A}',{app},'00000000-0000-4000-8000-000000000099',1)",runtime=True,fail=True))
        self.assertIn("matching stored artifact required",db(f"SELECT careerops.record_simulated_delivery('{A}',{app},'{req}',99)",runtime=True,fail=True))
        self.assertIn("permission denied",db("SELECT * FROM careerops.simulation_ledger",runtime=True,fail=True))
        self.assertIn("permission denied",db("UPDATE careerops.simulation_ledger SET status='SENT'",runtime=True,fail=True))
        self.assertIn("check constraint",db("UPDATE careerops.simulation_ledger SET status='SENT'",fail=True))
        db(f"SELECT careerops.set_controls('{A}',true,10)")
        self.assertIn("simulation disabled",db(cmd,runtime=True,fail=True))
        print("PASS: durable simulated ledger linked to reservation and artifacts, idempotency, stop, zero sends",flush=True)
