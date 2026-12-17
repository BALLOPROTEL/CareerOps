"""Offline batch planning, using only the approved J02 profile.
No HTTP, database writes, external application or reservation.
"""
from collections import defaultdict
from dataclasses import dataclass
from careerops.discovery import rank
from careerops.domain import _normalise
from careerops.persistence import profile_payload

@dataclass(frozen=True)
class PlannedOffer:
    offer: object
    qualification: object
    decision: str
    reason: str

def plan_batch(repository, offers):
    """Read approved profile and simulation status, then build a deterministic review queue.

    No allocation of quota or claim of application success. Current stop is respected;
    the future write path must recheck it atomically at reservation time.
    """
    status=repository.simulation_status()
    if not isinstance(status,dict) or status.get("mode")!="simulation" or status.get("emergency_stop") is not False or status.get("applications_sent")!=0:
        raise PermissionError("Simulation disabled or invalid state")
    profile=repository.approved_profile()
    if not isinstance(profile,dict) or not isinstance(profile.get("version"),int) or profile["version"]<1:
        raise PermissionError("Approved profile required")
    profile_payload(profile.get("data"))
    if not isinstance(offers,(list,tuple)) or len(offers)>5000:
        raise ValueError("Invalid batch")
    quota=status.get("daily_limit")
    used=status.get("simulated_today")
    if type(quota) is not int or type(used) is not int or not 1<=quota<=10 or used<0:
        raise ValueError("Invalid quota state")
    remaining=max(0,quota-used)
    identities=defaultdict(set)
    titles=defaultdict(list)
    for offer in offers:
        identity=(offer.source,offer.external_id)
        key=offer.canonical_key(repository.tenant_id)
        identities[identity].add(key)
        titles[(_normalise(offer.employer),_normalise(offer.title))].append(offer)
    ambiguous=set()
    for group in titles.values():
        # A reference-less title shared by distinct source IDs is not enough to assert
        # that the offers are the same opening, even if the canonical key matches.
        if len({(o.source,o.external_id) for o in group})>1 and any(not o.reference.strip() for o in group):
            ambiguous.update((o.source,o.external_id) for o in group)
    seen=set()
    result=[]
    planned=0
    for offer,q in rank(offers,profile["data"]):
        identity=(offer.source,offer.external_id)
        key=offer.canonical_key(repository.tenant_id)
        if len(identities[identity])>1:
            decision,reason="review","source_identity_conflict"
        elif identity in ambiguous:
            decision,reason="review","ambiguous_reference"
        elif key in seen:
            decision,reason="duplicate","canonical_duplicate"
        elif q.decision!="priority":
            decision,reason="review","qualification_review"
        elif planned>=remaining:
            decision,reason="deferred","daily_capacity"
        else:
            decision,reason="planned_simulation","priority"
            planned+=1
        seen.add(key)
        result.append(PlannedOffer(offer,q,decision,reason))
    return {"profile_version":profile["version"],"remaining_capacity":remaining,"planned":planned,"applications_sent":0,"items":result}
