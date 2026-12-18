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

def skill_text(text,context):
    """Expand bare operational nouns in comma-separated skills, not mission prose."""
    text=display_text(text,context)
    if context!="production": return text
    aliases={"incidents":"traitements d’incidents","incident":"traitement d’incidents",
             "batch":"supervision batch","change":"gestion du change"}
    # Exact tokens only; preserve existing descriptions and punctuation.
    return ", ".join(aliases.get(part.strip().rstrip(".").casefold(),part.strip().rstrip("."))+
                     ("." if part.strip().endswith(".") else "") for part in text.split(","))

def _join(values):
    return ", ".join(values[:-1])+" et "+values[-1] if len(values)>1 else values[0] if values else ""

def _activities(selection,context,wanted):
    labels={"incidents":"le traitement d’incidents","incident":"le traitement d’incidents",
            "batch":"la supervision batch","supervision":"la supervision",
            "autosys":"l’ordonnancement AutoSys","changements":"la gestion du change",
            "change":"la gestion du change","déploiement":"les déploiements applicatifs",
            "déploiements":"les déploiements applicatifs","automatisation":"l’automatisation",
            "scripting":"le scripting","openshift":"l’utilisation d’OpenShift","iac":"l’Infrastructure as Code",
            "ci/cd":"les pipelines CI/CD",
            "observabilité":"l’observabilité","observability":"l’observabilité",
            "sauvegarde":"les sauvegardes","sauvegardes":"les sauvegardes"}
    found={}
    for fact in sorted(selection.facts,key=lambda f:(f.section=="skill",-relevance(f,wanted))):
        if fact.context!=context or fact.section not in {"experience","project","skill"}: continue
        for tag in fact.tags:
            norm=_normalise(tag)
            if norm in wanted and norm not in {"production","production it","projet","devops","qualité","informatique"}:
                label=labels.get(norm,display_text(tag,context))
                found.setdefault(label.casefold(),label)
    values=list(found.values())
    if "l’ordonnancement autosys" in found and "la supervision batch" in found:
        values=[x for x in values if x!="la supervision"]
    return values[:3]

def intro_text(selection,keywords,*,availability=None,contract_types=()):
    """Fact-grounded narrative, with separate current role, studies and projects.
    Every personal claim comes from selected approved evidence, not the advert.
    """
    from datetime import date
    wanted={_normalise(k) for k in keywords}
    if not wanted: return ""
    facts=[f for f in selection.facts if f.approved]
    current=[]
    for f in facts:
        parts=role_parts(f)
        if f.context=="production" and parts and parts[2].casefold().startswith("depuis "):
            current.append(parts)
    edu=None
    for f in facts:
        if f.section!="education" or "(en cours)" not in f.text: continue
        school,sep,degree=f.text.partition(" — ")[2].partition(" : ")
        if sep:
            # Remove only the status already conveyed by "je prépare".
            edu=(school.strip(),degree.replace(" (en cours)","").rstrip("."))
            break
    sentences=[]
    if len(current)==1:
        employer,role,_,_=current[0]
        if edu:
            school,degree=edu
            short=degree.split(", titre RNCP",1)[0]
            sentences.append(f"{role} chez {employer}, je prépare actuellement un {short} ({school})." if short.startswith(("Mastère","Master","Bachelor")) else f"{role} chez {employer}, je poursuis une formation : {short} ({school}).")
        else:
            sentences.append(f"Actuellement {role[0].lower()+role[1:]} chez {employer}.")
    prod=_activities(selection,"production",wanted)
    projects=_activities(selection,"project",wanted)
    other=_activities(selection,"other",wanted)
    if prod:
        sentences.append("En production IT, j’interviens notamment sur "+_join(prod)+".")
    if projects:
        sentences.append("Mes projets techniques me permettent de travailler sur "+_join(projects)+".")
    elif other:
        sentences.append("Mon parcours couvre également "+_join(other)+".")
    if availability and sentences:
        day=date.fromisoformat(availability)
        if day.isoformat()!=availability: raise ValueError("Invalid availability")
        months=("janvier","février","mars","avril","mai","juin","juillet","août","septembre","octobre","novembre","décembre")
        cdi=any(_normalise(x)=="cdi" for x in contract_types)
        sentences.append(("Je recherche un CDI à partir de " if cdi else "Je suis disponible à partir de ")+months[day.month-1]+" "+str(day.year)+".")
    return " ".join(sentences)

def skill_label(fact):
    tags={_normalise(t) for t in fact.tags}
    if fact.context=="production": return "Production IT"
    if fact.context=="project": return "CI/CD & projets techniques" if tags & {"ci/cd","docker","kubernetes","git"} else "Projets techniques"
    if tags & {"dynatrace","observabilité","observability"}: return "Observabilité"
    return "Développement & systèmes" if tags & {"node.js","javascript","postgresql","redis"} else "Compétences complémentaires"

def skill_line(fact):
    label=skill_label(fact)
    value=skill_text(fact.text,fact.context)
    if label=="Observabilité":
        parts=[p.strip().rstrip(".") for p in value.split(",")]
        distinct=[p for p in parts if _normalise(p)!=_normalise(label)]
        if distinct:
            value=", ".join(distinct)+("." if value.endswith(".") else "")
    return label+" : "+value
