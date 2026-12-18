"""Read-only composition from approved documentary and qualification profiles."""
from dataclasses import dataclass
from hashlib import sha256
import re
import json
from careerops.cv_store import approved_document
from careerops.cv_message import make_message,ApplicationDraft
from careerops.cv_pdf import render_cv
from careerops.domain import _normalise
from careerops.persistence import profile_payload

@dataclass(frozen=True)
class DraftBundle:
    documentary_version: int
    qualification_version: int
    selected_fact_ids: tuple[str,...]
    unmatched_keywords: tuple[str,...]
    pdf: bytes
    message: ApplicationDraft
    cv_sha256: str
    message_sha256: str
    requires_review: bool=True
    applications_sent: int=0

def compose_draft(repository,offer,*,limit=15):
    """No quota consumption, network, file write or send. Review before any use.
    Only approved facts/tags can drive the CV; arbitrary offer prose cannot add claims.
    """
    state=repository.simulation_status()
    if not isinstance(state,dict) or state.get("mode")!="simulation" or state.get("emergency_stop") is not False or state.get("applications_sent")!=0:
        raise PermissionError("Simulation disabled")
    qualified=repository.approved_profile()
    if not isinstance(qualified,dict) or type(qualified.get("version")) is not int or qualified["version"]<1:
        raise PermissionError("Approved qualification profile required")
    profile_payload(qualified.get("data"))
    profile=approved_document(repository)
    text=_normalise(offer.title+" "+offer.description)
    tags={tag for f in profile.facts if f.approved for tag in f.tags}
    keywords=tuple(sorted(t for t in tags if re.search(r"(?<!\w)"+re.escape(_normalise(t))+r"(?!\w)",text)))[:100]
    selection=profile.select(keywords,limit=limit)
    pdf=render_cv(profile,selection,target_title=offer.title,keywords=keywords,
                  availability=qualified["data"]["availability"],
                  contract_types=qualified["data"].get("contract_types",()))
    message=make_message(profile,selection,employer=offer.employer,title=offer.title,reference=offer.reference,keywords=keywords,availability=qualified["data"]["availability"])
    return DraftBundle(profile.version,qualified["version"],tuple(f.id for f in selection.facts),selection.unmatched_keywords,pdf,message,sha256(pdf).hexdigest(),sha256((message.subject+"\n"+message.body).encode()).hexdigest())

def store_bundle(repository,application_id,bundle):
    """Persist a review-only bundle; caller commits/rolls back the transaction."""
    if not isinstance(bundle,DraftBundle) or bundle.requires_review is not True or bundle.applications_sent!=0:
        raise ValueError("Invalid draft bundle")
    message=bundle.message.subject+"\n"+bundle.message.body
    if sha256(bundle.pdf).hexdigest()!=bundle.cv_sha256 or sha256(message.encode()).hexdigest()!=bundle.message_sha256:
        raise ValueError("Artifact digest mismatch")
    result=repository._scalar(
        "SELECT careerops.store_cv_artifacts(%s::uuid,%s::bigint,%s::integer,%s::integer,%s::jsonb,%s::bytea,%s)",
        (repository.tenant_id,application_id,bundle.documentary_version,bundle.qualification_version,
         json.dumps(bundle.selected_fact_ids),bundle.pdf,message))
    expected={"cv_sha256":bundle.cv_sha256,"message_sha256":bundle.message_sha256,"requires_review":True,"applications_sent":0}
    if result!=expected:
        raise ValueError("Unexpected storage acknowledgement; rollback required")
    return result
