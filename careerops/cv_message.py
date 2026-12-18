"""Deterministic personalized application drafts from approved facts only.
No email address resolution, sending, external generation or live side effects.
"""
from dataclasses import dataclass
from datetime import date
import unicodedata
from careerops.cv_document import DocumentProfile
from careerops.cv_facts import CVSelection
from careerops.domain import _normalise
from careerops.cv_editorial import display_text, role_parts, skill_text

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
    # Relevance comes before context variety. A second production achievement
    # is preferable to an unrelated stage when it better fits the vacancy.
    matched=[f for f in others if score(f)>0]
    if matched:
        facts.append(min(matched,key=lambda f:(-score(f),f.context==first.context,profile.facts.index(f))))
    elif first is not None and score(first)==0 and others:
        facts.append(others[0])
    if not facts: raise ValueError("No relevant approved facts")
    subject=f"Candidature - {title}"+(f" ({ref})" if ref else "")
    if len(subject)>200: raise ValueError("Subject too long")
    details="\n\n".join(message_evidence(f) for f in facts)
    timing=""
    if availability is not None:
        day=date.fromisoformat(availability)
        if day.isoformat()!=availability: raise ValueError("Invalid availability")
        months=("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")
        timing=f"\n\nJe suis disponible à partir de {months[day.month-1]} {day.year}."
    body=(f"Bonjour,\n\nJe souhaite vous présenter ma candidature à votre offre « {title} » chez {employer}. "
          "Mon parcours m'a permis de développer des compétences que je souhaite mettre au service de votre équipe.\n\n"+details+timing+
          "\n\nJe serais ravi d'échanger avec vous sur les besoins du poste et mon parcours.\n\nCordialement,\n"+profile.name)
    return ApplicationDraft(subject,body,tuple(f.id for f in facts))

def message_evidence(fact):
    """Controlled prose based on a single approved fact. No external generation."""
    text=display_text(fact.text,fact.context)
    prefix,sep,tail=text.partition(" — ")
    parts=role_parts(fact)
    def lower_initial(value):
        return value[0].lower()+value[1:] if len(value)>1 and value[1].islower() else value
    if fact.section=="experience" and parts:
        employer,role,when,mission=parts
        sentence=f"Mon expérience chez {employer} ({role}, {when})"
        if mission:
            return sentence+" comprend notamment : "+lower_initial(display_text(mission,fact.context))
        return sentence+"."
    if fact.section=="experience" and sep:
        return f"Chez {prefix}, mes missions comprennent notamment : "+lower_initial(tail)
    if fact.section=="project" and sep:
        return f"Le projet {prefix} illustre également mon parcours technique : "+lower_initial(tail)
    if fact.section=="project":
        return "Mes projets techniques comprennent notamment : "+text
    if fact.section=="experience":
        return ("Mon expérience en production comprend notamment : " if fact.context=="production"
                else "Mon parcours professionnel comprend notamment : ")+text
    return "Mes compétences comprennent notamment : "+skill_text(fact.text,fact.context)
