"""Trusted single-operator documentary persistence. No files written or network calls."""
from dataclasses import asdict
import json
from careerops.cv_document import DocumentProfile,load_document

def draft_payload(profile):
    if not isinstance(profile,DocumentProfile) or profile.approved:
        raise PermissionError("Unapproved documentary draft required")
    raw=json.dumps(asdict(profile),ensure_ascii=False,allow_nan=False)
    load_document(raw)
    return raw

def approved_document(repository):
    raw=repository._scalar("SELECT careerops.approved_cv_document(%s::uuid)",(repository.tenant_id,))
    if raw is None:
        raise PermissionError("Approved documentary profile required")
    doc=load_document(json.dumps(raw,ensure_ascii=False))
    if not doc.approved:
        raise PermissionError("Document approval required")
    return doc
