"""Simulation-only J05 handoff and registry export.
No Gmail SDK, OAuth, SMTP, HTTP, real recipient lookup or sending.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
from uuid import UUID
import csv
import json
import re
import unicodedata

def _field(value,limit):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value):
        raise ValueError("Invalid registry field")
    return value.strip()

@dataclass(frozen=True)
class SimulationRecord:
    tenant_id: str
    application_id: int
    reservation_id: str
    employer: str
    title: str
    cv_sha256: str
    message_sha256: str
    observed_at: datetime
    def __post_init__(self):
        if str(UUID(self.tenant_id))!=self.tenant_id or str(UUID(self.reservation_id))!=self.reservation_id:
            raise ValueError("Canonical UUID required")
        if type(self.application_id) is not int or self.application_id<1:
            raise ValueError("Invalid application")
        _field(self.employer,250)
        _field(self.title,250)
        if not all(re.fullmatch(r"[a-f0-9]{64}",v) for v in (self.cv_sha256,self.message_sha256)):
            raise ValueError("Invalid artifact digest")
        if not isinstance(self.observed_at,datetime) or self.observed_at.utcoffset() is None:
            raise ValueError("Timezone-aware timestamp required")

    @property
    def idempotency_key(self):
        raw=json.dumps([self.tenant_id,self.application_id,self.reservation_id],separators=(",",":"))
        return sha256(raw.encode()).hexdigest()

    @property
    def status(self): return "SIMULATED_NOT_SENT"

class SimulationLedger:
    """In-memory reference contract; durable transactions must be added before deployment."""
    def __init__(self):
        self._records={}
        self._apps={}
    def append(self,record):
        if not isinstance(record,SimulationRecord):
            raise TypeError("Simulation record required")
        key=record.idempotency_key
        app=(record.tenant_id,record.application_id)
        existing=self._records.get(key)
        if existing is not None:
            if existing!=record:
                raise ValueError("Conflicting retry: reconcile")
            return False
        if app in self._apps:
            raise ValueError("Duplicate application: reconcile")
        self._records[key]=record
        self._apps[app]=key
        return True
    @property
    def applications_sent(self): return 0
    @property
    def simulations(self): return len(self._records)
    def export_csv(self):
        output=StringIO(newline="")
        writer=csv.writer(output,lineterminator="\n",quoting=csv.QUOTE_ALL)
        writer.writerow(["idempotency_key","application_id","employer","title","status","timestamp_utc","cv_sha256","message_sha256"])
        for key,r in sorted(self._records.items()):
            writer.writerow([key,r.application_id,_cell(r.employer),_cell(r.title),r.status,r.observed_at.astimezone(timezone.utc).isoformat(),r.cv_sha256,r.message_sha256])
        return output.getvalue()

def _cell(value):
    # Prevent spreadsheet formula interpretation, including leading whitespace.
    v=value.lstrip()
    return "'"+value if v and v[0] in "=+-@" else value

def record_simulated_delivery(repository,application_id,reservation_id,documentary_version):
    """Database-backed simulation acknowledgement, not provider evidence.
    Caller owns transaction; SQL validates actual reservation and stored artifact.
    """
    if type(application_id) is not int or application_id<1 or type(documentary_version) is not int or documentary_version<1:
        raise ValueError("Invalid application or version")
    result=repository._scalar(
        "SELECT careerops.record_simulated_delivery(%s::uuid,%s::bigint,%s::uuid,%s::integer)",
        (repository.tenant_id,application_id,str(UUID(str(reservation_id))),documentary_version))
    if not isinstance(result,dict) or result.get("status")!="SIMULATED_NOT_SENT" or result.get("applications_sent")!=0:
        raise ValueError("Unexpected ledger acknowledgement; rollback required")
    return result
