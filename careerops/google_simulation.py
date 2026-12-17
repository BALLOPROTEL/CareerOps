"""Local-only Google transport contracts: no Google API, OAuth or network.
Payloads are synthetic. The simulation cannot produce provider evidence.
"""
from dataclasses import dataclass
from hashlib import sha256
from email.message import EmailMessage
from email import policy
from email.utils import parseaddr
import re
import unicodedata
from careerops.delivery_ledger import SimulationRecord,_cell

def _safe(v,limit):
    if not isinstance(v,str) or not v.strip() or len(v)>limit or any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in v):
        raise ValueError("Invalid header or cell")
    return v

@dataclass(frozen=True)
class GmailPreview:
    mime: bytes
    sha256: str
    status: str="SIMULATED_NOT_SENT"
    applications_sent: int=0

def gmail_preview(record,*,subject,body,pdf):
    if not isinstance(record,SimulationRecord):
        raise TypeError("Simulation record required")
    _safe(subject,200)
    if not isinstance(body,str) or not body or len(body.encode())>32768 or "\x00" in body:
        raise ValueError("Invalid body")
    if not isinstance(pdf,bytes) or not pdf.startswith(b"%PDF-") or len(pdf)>2097152:
        raise ValueError("Invalid PDF")
    if sha256(pdf).hexdigest()!=record.cv_sha256 or sha256((subject+"\n"+body).encode()).hexdigest()!=record.message_sha256:
        raise ValueError("Artifact digest mismatch")
    message=EmailMessage(policy=policy.SMTP)
    # Fixed RFC-reserved domains, never candidate/recruiter mail addresses.
    message["From"]="careerops@example.invalid"
    message["To"]="simulation@example.invalid"
    message["Subject"]=subject
    message["X-CareerOps-Mode"]="simulation"
    message.set_content(body)
    message.add_attachment(pdf,maintype="application",subtype="pdf",filename="CV-simulation.pdf")
    message.set_boundary("careerops-"+record.idempotency_key[:40])
    raw=message.as_bytes()
    return GmailPreview(raw,sha256(raw).hexdigest())

class LocalSheets:
    """Mock dedicated tab only; exact row idempotency, never modifies external sheets."""
    tab="CareerOps_SIMULATION"
    def __init__(self):
        self._rows={}
    def upsert(self,record):
        if not isinstance(record,SimulationRecord):
            raise TypeError("Simulation record required")
        row=(record.idempotency_key,str(record.application_id),_cell(record.employer),_cell(record.title),record.status,record.observed_at.isoformat(),record.cv_sha256,record.message_sha256)
        old=self._rows.get(record.idempotency_key)
        if old is not None and old!=row:
            raise ValueError("Conflicting simulated row; reconcile")
        self._rows[record.idempotency_key]=row
        return {"tab":self.tab,"valueInputOption":"RAW","status":"SIMULATED_NOT_SENT","inserted":old is None,"applications_sent":0}
    def rows(self):
        return tuple(self._rows[k] for k in sorted(self._rows))
