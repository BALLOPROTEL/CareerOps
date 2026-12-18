"""J10 volume acceptance on a disposable CI database, never on a VPS."""
import json
import os
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4

from test_postgres import db, quote, ingest, prepare, controls, reserve
from test_document_to_ledger import transaction
from careerops.cv_bundle import compose_draft
from careerops.discovery import Offer
from careerops.delivery_ledger import read_simulation_page, export_simulation_page
from careerops.google_simulation import gmail_preview, LocalSheets

T="00000000-0000-4000-8000-000000000010"

class FixtureRepository:
    tenant_id=T
    def approved_profile(self):
        return json.loads(db(f"SELECT careerops.approved_profile('{T}')",runtime=True))
    def simulation_status(self):
        return json.loads(db(f"SELECT careerops.simulation_status('{T}')",runtime=True))
    def _scalar(self,statement,params):
        if statement=="SELECT careerops.approved_cv_document(%s::uuid)" and params==(T,):
            return json.loads(db(f"SELECT careerops.approved_cv_document('{T}')",runtime=True))
        if statement=="SELECT careerops.simulation_ledger_page(%s::uuid,%s::bigint,%s::integer)":
            tenant,after,size=params
            assert tenant==T and type(after) is int and type(size) is int
            return json.loads(db(f"SELECT careerops.simulation_ledger_page('{T}',{after},{size})",runtime=True))
        raise AssertionError("Unexpected read")

@unittest.skipUnless(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("COMPOSE_PROJECT_NAME")=="careerops-j02-ci","Disposable CI only")
class BatchAcceptance(unittest.TestCase):
    def test_twenty_dossiers_two_quota_windows(self):
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{T}')")
        payload=json.dumps({"target_roles":["DevOps","Cloud"],"skills":["Linux"],"availability":"2027-09-01","contract_types":["CDI"]})
        self.assertEqual(db(f"SELECT careerops.put_profile('{T}',{quote(payload)}::jsonb)",runtime=True),"1")
        db(f"SELECT careerops.approve_profile('{T}',1)")
        draft=json.loads(Path("fixtures/cv.synthetic.json").read_text())
        draft["approved"]=False
        self.assertEqual(db(f"SELECT careerops.put_cv_document('{T}',{quote(json.dumps(draft))}::jsonb)"),"1")
        db(f"SELECT careerops.approve_cv_document('{T}',1)")
        repo=FixtureRepository()
        controls(T,False)
        cases={}
        for i in range(1,21):
            title,desc=(("devops junior","Linux Docker Kubernetes CI/CD"),("cloud junior","Docker Kubernetes Git PostgreSQL"),("production it junior","Linux scripting automatisation production"))[(i-1)%3]
            ref=f"batch-j10-{i}"
            offer=Offer("fixture",ref,"fictional co",title,"https://example.invalid/job/"+ref,desc,"Paris","CDI",ref)
            bundle=compose_draft(repo,offer)
            self.assertTrue(bundle.requires_review)
            self.assertEqual(bundle.applications_sent,0)
            self.assertNotIn("unverified",bundle.selected_fact_ids)
            app=prepare(T,ingest(T,ref,title=title),channel="email")
            req=str(uuid4())
            message=bundle.message.subject+"\n"+bundle.message.body
            store=f"careerops.store_cv_artifacts('{T}',{app},1,1,{quote(json.dumps(bundle.selected_fact_ids))}::jsonb,decode('{bundle.pdf.hex()}','hex'),{quote(message)})"
            reservation=f"careerops.reserve_simulation('{T}',{app},'{req}')"
            record=f"careerops.record_simulated_delivery('{T}',{app},'{req}',1)"
            sql=f"""
DO $batch$
DECLARE a jsonb; l jsonb; r text;
BEGIN
 a := {store};
 IF a->>'cv_sha256' IS DISTINCT FROM '{bundle.cv_sha256}' OR a->>'message_sha256' IS DISTINCT FROM '{bundle.message_sha256}' THEN RAISE EXCEPTION 'Digest mismatch'; END IF;
 r := {reservation};
 IF r NOT IN ('simulated','already_simulated') THEN RAISE EXCEPTION 'Reservation blocked: %',r; END IF;
 l := {record};
 IF l->>'status' IS DISTINCT FROM 'SIMULATED_NOT_SENT' OR l->>'applications_sent' IS DISTINCT FROM '0' THEN RAISE EXCEPTION 'Invalid ledger status'; END IF;
END $batch$;
"""
            if i==11:
                self.assertEqual(repo.simulation_status()["simulated_today"],10)
                self.assertIn("quota_reached",transaction(sql,fail=True))
                for table in ("cv_artifacts","reservations","simulation_ledger"):
                    self.assertEqual(db(f"SELECT count(*) FROM careerops.{table} WHERE tenant_id='{T}'"),"10")
                # Model a previous quota date, not elapsed time. Only this
                # synthetic tenant in the disposable CI database is altered.
                db(f"UPDATE careerops.reservations SET quota_day=quota_day-1 WHERE tenant_id='{T}'")
                self.assertEqual(repo.simulation_status()["simulated_today"],0)
                first_app=next(iter(cases))
                self.assertEqual(reserve(T,first_app),"duplicate")
            transaction(sql)
            transaction(sql)
            cases[app]=(bundle,req)
        self.assertEqual(len(cases),20)
        self.assertEqual(repo.simulation_status()["simulated_today"],10)
        self.assertEqual(repo.simulation_status()["applications_sent"],0)
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{T}'"),"20")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.cv_artifacts WHERE tenant_id='{T}'"),"20")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.simulation_ledger WHERE tenant_id='{T}' AND status='SIMULATED_NOT_SENT'"),"20")
        self.assertEqual(db(f"SELECT count(DISTINCT quota_day) FROM careerops.reservations WHERE tenant_id='{T}'"),"2")
        cursor=0
        seen=[]
        sheets=LocalSheets()
        while True:
            rows=read_simulation_page(repo,after_id=cursor,page_size=7)
            if not rows: break
            csv,next_cursor=export_simulation_page(repo,after_id=cursor,page_size=7)
            self.assertNotIn("camille@example.invalid",csv)
            self.assertEqual(csv.count("SIMULATED_NOT_SENT"),len(rows))
            for row in rows:
                bundle,req=cases[row.application_id]
                self.assertEqual((row.cv_sha256,row.message_sha256,row.reservation_id),(bundle.cv_sha256,bundle.message_sha256,req))
                mime=gmail_preview(row,subject=bundle.message.subject,body=bundle.message.body,pdf=bundle.pdf)
                parsed=BytesParser(policy=policy.default).parsebytes(mime.mime)
                self.assertEqual(parsed["To"],"simulation@example.invalid")
                self.assertEqual(next(parsed.iter_attachments()).get_payload(decode=True),bundle.pdf)
                self.assertTrue(sheets.upsert(row)["inserted"])
                self.assertFalse(sheets.upsert(row)["inserted"])
                seen.append(row.application_id)
            self.assertEqual(next_cursor,rows[-1].application_id)
            cursor=next_cursor
        self.assertEqual(set(seen),set(cases))
        self.assertEqual(len(seen),20)
        self.assertEqual(len(sheets.rows()),20)
        controls(T,True)
        with self.assertRaises(PermissionError): compose_draft(repo,offer)
        self.assertIn("simulation disabled",transaction(sql,fail=True))
        self.assertEqual(repo.simulation_status()["applications_sent"],0)
        print("PASS J10: 20 synthetic PDF/SQL/MIME/Sheets dossiers, two modeled quota windows, quota rollback, retries, pagination, stop, zero sends",flush=True)
