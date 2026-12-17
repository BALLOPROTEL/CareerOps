from dataclasses import replace
from datetime import datetime,timezone
from hashlib import sha256
from email import policy
from email.parser import BytesParser
import unittest
from careerops.delivery_ledger import SimulationRecord
from careerops.google_simulation import gmail_preview,LocalSheets

PDF=b"%PDF-1.4 synthetic bytes"
SUBJECT="Candidature fictive"
BODY="Bonjour, simulation uniquement."
R=SimulationRecord("00000000-0000-4000-8000-000000000001",1,"00000000-0000-4000-8000-000000000002","=1+1","DevOps",sha256(PDF).hexdigest(),sha256((SUBJECT+"\n"+BODY).encode()).hexdigest(),datetime(2026,12,17,tzinfo=timezone.utc))
class GoogleSimulationTests(unittest.TestCase):
    def test_mime_attachment_and_no_real_recipient(self):
        a=gmail_preview(R,subject=SUBJECT,body=BODY,pdf=PDF)
        b=gmail_preview(R,subject=SUBJECT,body=BODY,pdf=PDF)
        self.assertEqual(a,b)
        m=BytesParser(policy=policy.default).parsebytes(a.mime)
        self.assertEqual(str(m["To"]),"simulation@example.invalid")
        self.assertEqual(m["X-CareerOps-Mode"],"simulation")
        self.assertEqual(next(m.iter_attachments()).get_payload(decode=True),PDF)
        self.assertEqual(a.applications_sent,0)
    def test_reject_injection_and_wrong_digest(self):
        with self.assertRaises(ValueError): gmail_preview(R,subject="x\nBcc: other",body=BODY,pdf=PDF)
        with self.assertRaises(ValueError): gmail_preview(R,subject=SUBJECT,body=BODY,pdf=PDF+b"x")
    def test_sheets_raw_and_idempotent(self):
        sheet=LocalSheets()
        self.assertTrue(sheet.upsert(R)["inserted"])
        self.assertFalse(sheet.upsert(R)["inserted"])
        self.assertEqual(sheet.upsert(R)["valueInputOption"],"RAW")
        self.assertEqual(sheet.rows()[0][2],"'=1+1")
        self.assertEqual(len(sheet.rows()),1)
        with self.assertRaises(ValueError): sheet.upsert(replace(R,title="Different"))
