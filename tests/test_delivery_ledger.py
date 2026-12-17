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
