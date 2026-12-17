from dataclasses import replace
from datetime import datetime,timezone
import csv
import io
import unittest
from careerops.delivery_ledger import SimulationRecord,SimulationLedger

RECORD=SimulationRecord("00000000-0000-4000-8000-000000000001",1,"00000000-0000-4000-8000-000000000002","Fictional Co","Junior DevOps","a"*64,"b"*64,datetime(2026,12,17,tzinfo=timezone.utc))

class LedgerTests(unittest.TestCase):
    def test_idempotent_and_zero_send(self):
        ledger=SimulationLedger()
        self.assertTrue(ledger.append(RECORD))
        self.assertFalse(ledger.append(RECORD))
        self.assertEqual(ledger.simulations,1)
        self.assertEqual(ledger.applications_sent,0)
        self.assertIn("SIMULATED_NOT_SENT",ledger.export_csv())
    def test_conflict_requires_reconciliation(self):
        ledger=SimulationLedger()
        ledger.append(RECORD)
        with self.assertRaises(ValueError): ledger.append(replace(RECORD,cv_sha256="c"*64))
        with self.assertRaises(ValueError): ledger.append(replace(RECORD,reservation_id="00000000-0000-4000-8000-000000000003"))
        self.assertEqual(ledger.simulations,1)
    def test_safe_csv(self):
        ledger=SimulationLedger()
        ledger.append(replace(RECORD,employer=" =1+1",title="@SUM(1,2)"))
        row=next(csv.DictReader(io.StringIO(ledger.export_csv())))
        self.assertEqual(row["employer"],"' =1+1")
        self.assertEqual(row["title"],"'@SUM(1,2)")
        self.assertEqual(row["status"],"SIMULATED_NOT_SENT")
    def test_invalid_input(self):
        with self.assertRaises(ValueError): replace(RECORD,title="Injected\nline")
        with self.assertRaises(ValueError): replace(RECORD,cv_sha256="unknown")
        with self.assertRaises(ValueError): replace(RECORD,observed_at=datetime(2026,12,17))

    def test_durable_page_export(self):
        from unittest.mock import Mock
        from careerops.delivery_ledger import export_simulation_page
        repo=Mock()
        repo.tenant_id=RECORD.tenant_id
        row={"application_id":1,"reservation_id":RECORD.reservation_id,"employer":"Fictional Co","title":"Junior DevOps","status":"SIMULATED_NOT_SENT","recorded_at":RECORD.observed_at.isoformat(),"cv_sha256":RECORD.cv_sha256,"message_sha256":RECORD.message_sha256}
        repo._scalar.return_value=[row]
        csv_text,cursor=export_simulation_page(repo)
        self.assertEqual(cursor,1)
        self.assertIn("SIMULATED_NOT_SENT",csv_text)
        repo._scalar.return_value=[dict(row,status="SENT")]
        with self.assertRaises(ValueError): export_simulation_page(repo)
        repo._scalar.return_value=[row]
        with self.assertRaises(ValueError): export_simulation_page(repo,after_id=1)
