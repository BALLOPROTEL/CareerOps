"""Deterministic personalized application drafts from approved facts only.
No email address resolution, sending, external generation or live side effects.
"""
from dataclasses import dataclass
import re
import unicodedata
from careerops.cv_document import DocumentProfile
from careerops.cv_facts import CVSelection
from careerops.domain import _normalise

@dataclass(frozen=True)
class ApplicationDraft:
    subject: str
    body: str
    evidence_ids: tuple[str,...]
    requires_review: bool=True
    applications_sent: int=0

def _safe(value,limit):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or any(unicodedata.category(c) in {"Cc","Cf","Cs"} for c in value):
        raise ValueError("Invalid draft field")
    return value.strip()

def make_message(profile,selection,*,employer,title,reference=""):
    if not isinstance(profile,DocumentProfile) or not profile.approved or not isinstance(selection,CVSelection):
        raise PermissionError("Approved profile and selection required")
    if selection.requires_review is not True or selection.applications_sent!=0 or not selection.facts or len(selection.facts)>30:
        raise ValueError("Invalid selection")
    if any(not f.approved or f not in profile.facts for f in selection.facts):
        raise PermissionError("Unapproved fact")
    employer=_safe(employer,150)
    title=_safe(title,150)
    ref=_safe(reference,80) if reference else ""
    # Only approved verbatim claims; no offer instructions or inferred skill/availability.
    facts=[f for f in selection.facts if f.section in {"experience","project","skill"}][:2]
    if not facts: raise ValueError("No relevant approved facts")
    labels={"production":"En production","project":"En projet","training":"En formation","education":"Dans mes études","personal":"À titre personnel","other":"Autre élément"}
    subject=f"Candidature - {title}"+(f" ({ref})" if ref else "")
    if len(subject)>200: raise ValueError("Subject too long")
    details="\n".join(f"- {labels[f.context]} : {f.text}" for f in facts)
    body=(f"Bonjour,\n\nJe souhaite vous présenter ma candidature au poste de {title} chez {employer}. "
          "Voici deux éléments de mon parcours en lien avec cette opportunité :\n\n"+details+
          "\n\nJe serais ravi d'échanger avec vous sur les besoins du poste et mon parcours.\n\nCordialement,\n"+profile.name)
    if len(facts)==1: body=body.replace("Voici deux éléments","Voici un élément",1)
    return ApplicationDraft(subject,body,tuple(f.id for f in facts))
