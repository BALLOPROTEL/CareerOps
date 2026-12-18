"""J08 local, synthetic reconciliation. Never reads or sends actual messages.

Structured event fields are supplied only by a trusted fixture harness. They are
not authentication, parsing, or provider evidence for a real mailbox.
"""
from dataclasses import dataclass, replace
from datetime import date
from enum import StrEnum
from threading import RLock
import re
from careerops.domain import State, Evidence, transition


class Intent(StrEnum):
    ACKNOWLEDGEMENT = "acknowledgement"
    REJECTION = "rejection"
    DELIVERY_FAILURE = "delivery_failure"
    AVAILABILITY = "availability"
    INTERVIEW = "interview"
    SALARY = "salary"
    DOCUMENTS = "documents"
    COMMITMENT = "commitment"
    UNKNOWN = "unknown"


def _identifier(value):
    return isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,128}",value) is not None


@dataclass(frozen=True)
class ApplicationFixture:
    tenant: str
    application: str
    account: str
    thread: str
    state: State
    simulated_not_sent: bool = True
    approved_availability: str | None = None

    def __post_init__(self):
        if not all(_identifier(v) for v in (self.tenant,self.application,self.account,self.thread)):
            raise ValueError("Invalid fixture identifiers")
        if not isinstance(self.state,State) or type(self.simulated_not_sent) is not bool:
            raise ValueError("Invalid fixture state")
        if self.approved_availability is not None:
            if date.fromisoformat(self.approved_availability).isoformat()!=self.approved_availability:
                raise ValueError("Invalid approved availability")


@dataclass(frozen=True)
class RecruiterEvent:
    tenant: str
    application: str
    account: str
    thread: str
    message: str
    intent: Intent
    evidence: Evidence | None = None
    verified: bool = False

    def __post_init__(self):
        if not all(_identifier(v) for v in (self.tenant,self.application,self.account,self.thread,self.message)):
            raise ValueError("Invalid event identifiers")
        if not isinstance(self.intent,Intent) or (self.evidence is not None and not isinstance(self.evidence,Evidence)):
            raise ValueError("Invalid event kind")
        if type(self.verified) is not bool:
            raise ValueError("Invalid fixture verification flag")


@dataclass(frozen=True)
class Reconciliation:
    status: str
    reason: str
    fixture_state: State | None = None
    draft: str | None = None
    requires_review: bool = True
    messages_sent: int = 0


_OUTCOMES={
    Intent.ACKNOWLEDGEMENT:(State.RECEIVED,Evidence.RECRUITER_ACK),
    Intent.REJECTION:(State.REJECTED,Evidence.RECRUITER_REJECTION),
    Intent.DELIVERY_FAILURE:(State.BOUNCED,Evidence.DELIVERY_FAILURE),
}


class LocalRecruiterReconciler:
    """In-memory test ledger, not the real application registry."""
    def __init__(self,fixtures):
        self._apps={}
        self._seen={}
        self._lock=RLock()
        threads=set()
        for app in fixtures:
            if not isinstance(app,ApplicationFixture):
                raise TypeError("Application fixture required")
            key=(app.tenant,app.application)
            thread=(app.tenant,app.account,app.thread)
            if key in self._apps or thread in threads:
                raise ValueError("Ambiguous fixture identity")
            self._apps[key]=app
            threads.add(thread)

    def state(self,tenant,application):
        with self._lock:
            return self._apps[(tenant,application)].state

    def evaluate(self,event,*,simulation=False,emergency_stop=True,source_authorized=False):
        if simulation is not True or emergency_stop is not False or source_authorized is not True:
            return Reconciliation("ACTION_REQUIRED","simulation or fixture authorization disabled")
        if not isinstance(event,RecruiterEvent) or event.verified is not True:
            return Reconciliation("ACTION_REQUIRED","verified structured fixture required")
        with self._lock:
            key=(event.tenant,event.application)
            app=self._apps.get(key)
            if app is None or (event.account,event.thread)!=(app.account,app.thread):
                return Reconciliation("ACTION_REQUIRED","application identity not matched")
            message_key=(event.tenant,event.account,event.message)
            old=self._seen.get(message_key)
            if old is not None:
                if old[0]!=event:
                    return Reconciliation("ACTION_REQUIRED","message identity conflict")
                return Reconciliation("DUPLICATE_IGNORED","already reconciled",app.state)
            if app.simulated_not_sent:
                return Reconciliation("ACTION_REQUIRED","unsent simulation cannot become a real outcome",app.state)
            if event.intent in _OUTCOMES:
                target,required=_OUTCOMES[event.intent]
                if event.evidence is not required:
                    return Reconciliation("ACTION_REQUIRED","matching outcome evidence required",app.state)
                if target==app.state:
                    result=Reconciliation("NO_CHANGE","fixture outcome already recorded",app.state)
                else:
                    try:
                        new_state=transition(app.state,target,event.evidence)
                    except ValueError:
                        return Reconciliation("ACTION_REQUIRED","invalid or uncertain transition",app.state)
                    self._apps[key]=replace(app,state=new_state)
                    result=Reconciliation("SIMULATED_RECONCILED","fixture state only",new_state)
            elif event.intent is Intent.AVAILABILITY:
                if event.evidence is not None:
                    return Reconciliation("ACTION_REQUIRED","mixed event requires review",app.state)
                if app.state not in {State.SENT,State.RECEIVED} or app.approved_availability is None:
                    return Reconciliation("ACTION_REQUIRED","approved availability or established submission missing",app.state)
                day=date.fromisoformat(app.approved_availability)
                months=("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")
                draft=f"Bonjour,\n\nJe vous remercie pour votre message. Je suis disponible à partir du {day.day} {months[day.month-1]} {day.year}.\n\nBien cordialement,"
                result=Reconciliation("DRAFT_REVIEW","availability only; no commitment or send",app.state,draft)
            else:
                result=Reconciliation("ACTION_REQUIRED","sensitive or unknown request; human review required",app.state)
            self._seen[message_key]=(event,result)
            return result
