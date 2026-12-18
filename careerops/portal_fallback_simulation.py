"""J06/J07 bridge for controlled local fixtures only. No provider access."""
from careerops.portal_simulation import FIXTURE_FIELDS, PortalResult, run_fixture
from careerops.fallback_simulation import FallbackDecision, LocalTinyFishSimulator, PrimaryOutcome

def preview_with_fallback(simulator,application_id,*,provider="generic",scenario="normal",
                          simulation=False,emergency_stop=True,source_authorized=False):
    """Run J06 locally; J07 may only handle an injected pre-launch failure.

    source_authorized is a fixture-harness flag, never proof of a real ATS permission.
    Any unexpected exception or ambiguous outcome requires human reconciliation.
    """
    if not isinstance(simulator,LocalTinyFishSimulator):
        raise TypeError("Local simulator required")
    if simulation is not True or emergency_stop is not False or source_authorized is not True:
        return FallbackDecision("ACTION_REQUIRED","simulation or fixture authorization disabled")
    if provider not in FIXTURE_FIELDS:
        return FallbackDecision("ACTION_REQUIRED","unsupported fixture provider")
    flags=dict(simulation=True,emergency_stop=False,source_authorized=True)
    if scenario=="synthetic_pre_launch_failure":
        # Explicit test injection before invocation of any browser function.
        # This is not a classification of a provider error.
        return simulator.evaluate(application_id,PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE,
                                  pre_action_proven=True,**flags)
    try:
        result=run_fixture(provider=provider,scenario=scenario,simulation=True,emergency_stop=False)
    except Exception:
        return FallbackDecision("ACTION_REQUIRED","primary outcome uncertain; human review required")
    if (isinstance(result,PortalResult) and result.status=="PREVIEW_ONLY"
        and result.reason=="human review required" and result.applications_sent==0
        and result.filled_fields==("name","email","cv")):
        return simulator.evaluate(application_id,PrimaryOutcome.PREVIEW_ONLY,**flags)
    # No automatic fallback for blockers, partial fills, unknown fields, or
    # ambiguous failures. Never infer pre-action evidence from a text message.
    return FallbackDecision("ACTION_REQUIRED","primary did not produce a verified local preview")
