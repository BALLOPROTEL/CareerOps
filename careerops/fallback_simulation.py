"""Local J07 fallback policy. No TinyFish SDK, HTTP, wallet, vault or real browser.
The caller is a trusted synthetic test harness, not a provider.
"""
from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from uuid import UUID

class PrimaryOutcome(str,Enum):
    PREVIEW_ONLY="preview_only"
    TECHNICAL_PRE_ACTION_FAILURE="technical_pre_action_failure"
    CAPTCHA="captcha"
    MFA="mfa"
    ACCESS_DENIED="access_denied"
    TERMS_REQUIRED="terms_required"
    UNKNOWN_QUESTION="unknown_question"
    NETWORK_BLOCKED="network_blocked"
    UNCERTAIN="uncertain"
    ALREADY_SUBMITTED="already_submitted"

@dataclass(frozen=True)
class FallbackDecision:
    status: str
    reason: str
    simulation_reference: str|None=None
    applications_sent: int=0
    provider_calls: int=0

class LocalTinyFishSimulator:
    """One local synthetic attempt per application and bounded session budget.
    Not a durable reservation, cost estimate, or evidence of provider activity.
    """
    def __init__(self,*,budget=3):
        if type(budget) is not int or not 0<=budget<=10:
            raise ValueError("Invalid local simulation budget")
        self.budget=budget
        self._attempts={}
    @property
    def attempts(self): return len(self._attempts)
    def evaluate(self,application_id,outcome,*,simulation=False,emergency_stop=True,source_authorized=False,pre_action_proven=False):
        if simulation is not True or emergency_stop is not False:
            return FallbackDecision("ACTION_REQUIRED","simulation disabled")
        if not isinstance(outcome,PrimaryOutcome):
            return FallbackDecision("ACTION_REQUIRED","unknown primary result")
        if outcome is PrimaryOutcome.PREVIEW_ONLY:
            return FallbackDecision("PREVIEW_ONLY","primary preview available")
        if outcome is not PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE:
            return FallbackDecision("ACTION_REQUIRED","primary outcome requires reconciliation or human review")
        if source_authorized is not True or pre_action_proven is not True:
            return FallbackDecision("ACTION_REQUIRED","source or pre-action evidence missing")
        key=str(UUID(str(application_id)))
        if key in self._attempts:
            return self._attempts[key]
        if self.attempts>=self.budget:
            return FallbackDecision("ACTION_REQUIRED","local simulation budget exhausted")
        ref="SIM-TINYFISH-"+sha256(("fixture:"+key).encode()).hexdigest()[:20]
        result=FallbackDecision("SIMULATED_PREVIEW_ONLY","synthetic fallback; human review required",ref)
        self._attempts[key]=result
        return result
