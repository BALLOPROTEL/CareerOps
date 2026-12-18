"""Presentation-only rules. No new facts, profile edits, or external generation."""
import re
from careerops.domain import _normalise

_ROLE=re.compile(r"^(?:alternant\b|alternante\b|alternance\b|stage\b|stagiaire\b|développeur\b|développeuse\b|ingénieur\b|ingénieure\b|consultant\b|consultante\b|technicien\b|technicienne\b|administrateur\b|administratrice\b|analyste\b|responsable\b|IT Ops\b)",re.IGNORECASE)

def employer_key(fact):
    prefix,sep,tail=fact.text.partition(" — ")
    return (fact.context,prefix) if sep and prefix.strip() and tail.strip() else (fact.context,fact.id)

def role_parts(fact):
    """Recognize only explicit role/date headings, never infer a position."""
    if fact.section!="experience": return None
    employer,sep,tail=fact.text.partition(" — ")
    if not sep or not employer.strip(): return None
    first,dot,mission=tail.partition(". ")
    if not dot and first.endswith("."): first=first[:-1]
    if not _ROLE.match(first) or "," not in first: return None
    role,when=first.split(",",1)
    if not re.search(r"\b(?:19|20)\d{2}\b",when): return None
    return employer,role.strip(),when.strip(),mission

def display_text(text,context):
    """Narrow editorial substitutions; facts and evidence IDs stay unchanged."""
    if context in {"production","project"}:
        text=re.sub(r"\bdes changements\b","du change",text)
        text=re.sub(r"\bchangements\b","change",text)
    if context=="project":
        text=text.replace(" (laboratoire)","").replace("(Kind, laboratoire)","(Kind)")
        text=text.replace("Kubernetes en laboratoire","Kubernetes dans le cadre du projet")
        text=text.replace("Déploiements en laboratoire Docker","Déploiements Docker")
    return text

def relevance(fact,keywords):
    wanted={_normalise(k) for k in keywords}
    return len(wanted & {_normalise(t) for t in fact.tags})

def intro_text(selection,keywords):
    """Short context-specific summary sourced only from selected approved tags."""
    wanted={_normalise(k) for k in keywords}
    if not wanted: return ""
    parts=[]
    for context,label in (("production","Mon expérience en production IT mobilise"),("project","Mes projets techniques mobilisent"),("other","Mon parcours couvre également")):
        found={}
        for fact in selection.facts:
            if fact.context!=context or fact.section not in {"experience","project","skill"}: continue
            for tag in fact.tags:
                norm=_normalise(tag)
                if norm in wanted and norm not in {"production","production it","projet","devops"}:
                    found.setdefault(norm,display_text(tag,context))
        if found:
            values=list(found.values())[:3]
            parts.append(label+" "+", ".join(values[:-1])+(" et " if len(values)>1 else "")+values[-1]+"." if len(values)>1 else label+" "+values[0]+".")
        if len(parts)==2: break
    return " ".join(parts)

def skill_label(fact):
    tags={_normalise(t) for t in fact.tags}
    if fact.context=="production": return "Production IT"
    if fact.context=="project": return "CI/CD & projets techniques" if tags & {"ci/cd","docker","kubernetes","git"} else "Projets techniques"
    if tags & {"dynatrace","observabilité","observability"}: return "Observabilité"
    return "Développement & systèmes" if tags & {"node.js","javascript","postgresql","redis"} else "Compétences complémentaires"
