"""CI-only vertical proof with a genuine PDF, PostgreSQL and local transports."""
import json
import subprocess
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import UUID

from test_postgres import db, quote, ingest, prepare, controls
from careerops.cv_bundle import compose_draft
from careerops.discovery import Offer
from careerops.delivery_ledger import read_simulation_page, export_simulation_page
from careerops.google_simulation import gmail_preview, LocalSheets

T = "00000000-0000-4000-8000-000000000004"
REQ = "00000000-0000-4000-8000-000000000044"

class FixtureRepository:
    tenant_id = T
    def approved_profile(self):
        return json.loads(db(f"SELECT careerops.approved_profile('{T}')", runtime=True))
    def simulation_status(self):
        return json.loads(db(f"SELECT careerops.simulation_status('{T}')", runtime=True))
    def _scalar(self, statement, params):
        if statement == "SELECT careerops.approved_cv_document(%s::uuid)" and params == (T,):
            return json.loads(db(f"SELECT careerops.approved_cv_document('{T}')", runtime=True))
        if statement == "SELECT careerops.simulation_ledger_page(%s::uuid,%s::bigint,%s::integer)":
            tenant, after, size = params
            assert tenant == T and type(after) is int and type(size) is int
            return json.loads(db(f"SELECT careerops.simulation_ledger_page('{T}',{after},{size})", runtime=True))
        raise AssertionError("Unexpected fixture read")

def transaction(sql, fail=False):
    # Synthetic payload only; stream PDF bytes on stdin rather than argv.
    result = subprocess.run(
        ["docker", "compose", "-p", "careerops-j02-ci", "exec", "-T",
         "postgres", "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
         "-U", "postgres", "-d", "careerops"],
        input="BEGIN; SET LOCAL ROLE careerops_runtime;\n"+sql+"\nCOMMIT;\n",
        capture_output=True, text=True, timeout=60)
    if fail:
        if result.returncode == 0:
            raise AssertionError("Unexpected transaction success")
        return result.stderr
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.strip()

class DocumentToLedgerTests(unittest.TestCase):
    def test_real_pdf_to_durable_simulation(self):
        UUID(T)
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{T}')")
        payload=json.dumps({"target_roles":["DevOps"],"skills":["Linux"],"availability":"2027-09-01"})
        self.assertEqual(db(f"SELECT careerops.put_profile('{T}',{quote(payload)}::jsonb)",runtime=True),"1")
        db(f"SELECT careerops.approve_profile('{T}',1)")
        draft=json.loads(Path("fixtures/cv.synthetic.json").read_text())
        draft["approved"]=False
        self.assertEqual(db(f"SELECT careerops.put_cv_document('{T}',{quote(json.dumps(draft))}::jsonb)"),"1")
        db(f"SELECT careerops.approve_cv_document('{T}',1)")
        repo=FixtureRepository()
        offer=Offer("fixture","vertical-1","fictional co","devops junior","https://example.invalid/job","Linux Docker Kubernetes CI/CD","Paris","CDI","vertical-1")
        with self.assertRaises(PermissionError):
            compose_draft(repo,offer)
        controls(T,False)
        bundle=compose_draft(repo,offer,limit=9)
        self.assertTrue(bundle.pdf.startswith(b"%PDF-"))
        self.assertTrue(bundle.requires_review)
        self.assertEqual(bundle.applications_sent,0)
        self.assertNotIn("unverified",bundle.selected_fact_ids)
        app=prepare(T,ingest(T,"vertical-1"),channel="email")
        text=bundle.message.subject+"\n"+bundle.message.body
        ids=quote(json.dumps(bundle.selected_fact_ids))
        store=f"careerops.store_cv_artifacts('{T}',{app},1,1,{ids}::jsonb,decode('{bundle.pdf.hex()}','hex'),{quote(text)})"
        reserve=f"careerops.reserve_simulation('{T}',{app},'{REQ}')"
        record=f"careerops.record_simulated_delivery('{T}',{app},'{REQ}',1)"
        # Prove rollback after both writes: failed ledger version consumes no quota.
        failed=f"SELECT {store}; SELECT {reserve}; SELECT careerops.record_simulated_delivery('{T}',{app},'{REQ}',99);"
        self.assertIn("matching stored artifact required",transaction(failed,fail=True))
        for table in ("cv_artifacts","reservations","simulation_ledger"):
            self.assertEqual(db(f"SELECT count(*) FROM careerops.{table} WHERE tenant_id='{T}'"),"0")
        sql=f"""
DO $proof$
DECLARE a jsonb; l jsonb; r text;
BEGIN
 a := {store};
 IF a->>'cv_sha256' IS DISTINCT FROM '{bundle.cv_sha256}' OR a->>'message_sha256' IS DISTINCT FROM '{bundle.message_sha256}' THEN RAISE EXCEPTION 'Digest mismatch'; END IF;
 r := {reserve};
 IF r NOT IN ('simulated','already_simulated') THEN RAISE EXCEPTION 'Reservation blocked'; END IF;
 l := {record};
 IF l->>'status' IS DISTINCT FROM 'SIMULATED_NOT_SENT' OR l->>'applications_sent' IS DISTINCT FROM '0' THEN RAISE EXCEPTION 'Invalid ledger status'; END IF;
END $proof$;
"""
        transaction(sql)
        transaction(sql)
        self.assertEqual(repo.simulation_status()["simulated_today"],1)
        self.assertEqual(repo.simulation_status()["applications_sent"],0)
        rows=read_simulation_page(repo)
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(row.cv_sha256,bundle.cv_sha256)
        self.assertEqual(row.message_sha256,bundle.message_sha256)
        mime=gmail_preview(row,subject=bundle.message.subject,body=bundle.message.body,pdf=bundle.pdf)
        parsed=BytesParser(policy=policy.default).parsebytes(mime.mime)
        self.assertEqual(parsed["To"],"simulation@example.invalid")
        self.assertEqual(next(parsed.iter_attachments()).get_payload(decode=True),bundle.pdf)
        sheets=LocalSheets()
        self.assertTrue(sheets.upsert(row)["inserted"])
        self.assertFalse(sheets.upsert(row)["inserted"])
        csv,cursor=export_simulation_page(repo)
        self.assertIn("SIMULATED_NOT_SENT",csv)
        self.assertEqual(cursor,app)
        self.assertNotIn("camille@example.invalid",csv)
        controls(T,True)
        with self.assertRaises(PermissionError):
            compose_draft(repo,offer)
        self.assertIn("simulation disabled",transaction(sql,fail=True))
        self.assertEqual(len(read_simulation_page(repo)),1)
        self.assertEqual(repo.simulation_status()["applications_sent"],0)
        print("PASS: real generated PDF, atomic simulated delivery, rollback, retry, MIME, CSV, mock Sheets, stop; zero sends",flush=True)
