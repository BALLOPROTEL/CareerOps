"""Deterministic personalized application drafts from approved facts only.
No email address resolution, sending, external generation or live side effects.
"""
from dataclasses import dataclass
from datetime import date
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

def make_message(profile,selection,*,employer,title,reference="",keywords=(),availability=None):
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
    wanted={_normalise(k) for k in keywords}
    candidates=[f for f in selection.facts if f.section in {"experience","project","skill"}]
    def score(f): return len(wanted & {_normalise(t) for t in f.tags})
    production=[f for f in candidates if f.section=="experience" and f.context=="production"]
    ranked=sorted(candidates,key=lambda f:(-score(f),f.section=="skill",profile.facts.index(f)))
    # Production remains a strong proof for IT roles, but a relevant different
    # professional experience may lead when the title is development-oriented.
    target=_normalise(title)
    dev_target=any(term in target for term in ("développeur","developpeur","developer","front-end","frontend","back-end","backend","full stack","fullstack"))
    experiences=[f for f in ranked if f.section=="experience"]
    first=(experiences[0] if dev_target and experiences else
           max(production,key=score) if production else None)
    if first is None and ranked: first=ranked[0]
    facts=[first] if first is not None else []
    # Prefer complementary evidence rather than repeating a skill list.
    others=[f for f in ranked if f!=first and f.section in {"experience","project"}]
    different=[f for f in others if first is not None and f.context!=first.context]
    if different or others: facts.append((different or others)[0])
    elif len(facts)==1:
        extra=next((f for f in ranked if f!=first),None)
        if extra is not None: facts.append(extra)
    if not facts: raise ValueError("No relevant approved facts")
    labels={"production":"En production","project":"En projet","training":"En formation","education":"Dans mes études","personal":"À titre personnel","other":"Autre élément"}
    subject=f"Candidature - {title}"+(f" ({ref})" if ref else "")
    if len(subject)>200: raise ValueError("Subject too long")
    details="\n\n".join(f"{labels[f.context]} : {f.text}" for f in facts)
    timing=""
    if availability is not None:
        day=date.fromisoformat(availability)
        if day.isoformat()!=availability: raise ValueError("Invalid availability")
        months=("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")
        timing=f"\n\nJe suis disponible à partir de {months[day.month-1]} {day.year}."
    body=(f"Bonjour,\n\nVotre offre « {title} » chez {employer} m'intéresse. "
          "Je vous propose ma candidature en m'appuyant sur les éléments suivants de mon parcours :\n\n"+details+timing+
          "\n\nJe serais ravi d'échanger avec vous sur les besoins du poste et mon parcours.\n\nCordialement,\n"+profile.name)
    if len(facts)==1: body=body.replace("les éléments suivants","l'élément suivant",1)
    return ApplicationDraft(subject,body,tuple(f.id for f in facts))
