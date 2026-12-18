"""Fact selection for a CV draft. Synthetic tests only; no rendering, sending or external AI."""
from dataclasses import dataclass
import re
from careerops.domain import _normalise

SECTIONS=("experience","project","education","certification","training","skill","language")
CONTEXTS=("production","project","training","education","personal","other")

@dataclass(frozen=True)
class Fact:
    id: str
    section: str
    context: str
    text: str
    tags: tuple[str,...]
    evidence_ref: str
    approved: bool=False
    def __post_init__(self):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",self.id):
            raise ValueError("Invalid fact id")
        if self.section not in SECTIONS or self.context not in CONTEXTS:
            raise ValueError("Invalid fact category")
        if self.section=="project" and self.context!="project":
            raise ValueError("Project facts must retain project context")
        if self.section=="training" and self.context!="training":
            raise ValueError("Training must retain training context")
        if not isinstance(self.text,str) or not self.text.strip() or len(self.text)>600 or any(ord(c)<32 for c in self.text):
            raise ValueError("Invalid fact text")
        if not isinstance(self.evidence_ref,str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,150}",self.evidence_ref):
            raise ValueError("Opaque evidence reference required")
        if type(self.approved) is not bool or not isinstance(self.tags,tuple) or len(self.tags)>40 or any(not isinstance(t,str) or not t.strip() or len(t)>100 for t in self.tags):
            raise ValueError("Invalid fact tags or approval")

@dataclass(frozen=True)
class CVSelection:
    facts: tuple[Fact,...]
    unmatched_keywords: tuple[str,...]
    requires_review: bool=True
    applications_sent: int=0

def select_facts(facts,keywords,*,limit=14):
    """Rank approved facts; preserve exact wording, category, provenance and context.
    No generated claims. Missing requirements remain explicit in a private review result.
    """
    if type(limit) is not int or not 1<=limit<=30:
        raise ValueError("Invalid selection limit")
    if len(facts)>500 or len(keywords)>100:
        raise ValueError("Input too large")
    if any(not isinstance(f,Fact) for f in facts):
        raise ValueError("Invalid fact")
    if len({f.id for f in facts})!=len(facts):
        raise ValueError("Duplicate fact id")
    if any(not isinstance(k,str) or not k.strip() or len(k)>100 for k in keywords):
        raise ValueError("Invalid keyword")
    wanted={_normalise(k) for k in keywords}
    approved=[f for f in facts if f.approved]
    def tags(f): return {_normalise(t) for t in f.tags}
    # Keep relevance deterministic, with reviewed source order as the tie-break.
    ranked=sorted(approved,key=lambda f:(-len(tags(f)&wanted),SECTIONS.index(f.section),facts.index(f)))
    # Preserve education and experience if available, regardless of keyword overlap.
    selected=[]
    for section in ("experience","education"):
        if len(selected)>=limit: break
        item=next((f for f in ranked if f.section==section),None)
        if item: selected.append(item)
    # For a full CV, reserve space for career breadth before keyword ranking.
    # A shared, explicit employer prefix is used only when present in the source.
    from careerops.cv_editorial import employer_key, role_parts
    def employer(f):
        return employer_key(f)
    def add(f):
        if len(selected)<limit and f not in selected:
            selected.append(f)
    if limit>=7:
        language=next((f for f in approved if f.section=="language"),None)
        if language is not None: add(language)
    if limit>=12:
        seen={employer(f) for f in selected if f.section=="experience"}
        for f in ranked:
            if f.section=="experience" and employer(f) not in seen and len(seen)<3:
                add(f)
                seen.add(employer(f))
        # Preserve the explicit role anchor of every selected employer, where
        # unique; a relevant task alone must not replace the candidate's title.
        for key in tuple(dict.fromkeys(employer(f) for f in selected if f.section=="experience")):
            anchors=[f for f in approved if f.section=="experience" and employer(f)==key and role_parts(f) is not None]
            if len(anchors)==1: add(anchors[0])
        for f in [f for f in approved if f.section=="education"][:4]:
            add(f)
        # A fuller CV prioritizes concrete professional evidence and skill
        # domains before filling remaining space with repeated project facts.
        if limit>=16:
            current_groups={employer(a) for a in selected if a.section=="experience"
                            and a.context=="production" and role_parts(a) is not None
                            and role_parts(a)[2].casefold().startswith("depuis ")}
            for item in ranked:
                if item.section=="experience" and employer(item) in current_groups and tags(item)&wanted:
                    if sum(a.section=="experience" and employer(a)==employer(item) for a in selected)<3:
                        add(item)
        skill=next((f for f in ranked if f.section=="skill"),None)
        if skill is not None: add(skill)
        if limit>=16:
            for item in ranked:
                if item.section!="skill" or item in selected or not tags(item)&wanted: continue
                if sum(a.section=="skill" for a in selected)>=3: break
                add(item)
        # Preserve up to two distinct relevant projects before extra detail.
        project_keys=set()
        for item in ranked:
            if item.section!="project" or employer(item) in project_keys: continue
            if project_keys and not tags(item)&wanted: continue
            if len(project_keys)>=2: break
            add(item)
            if item in selected: project_keys.add(employer(item))
        if limit>=16:
            # A selected project can carry explicit leadership evidence. Do not
            # infer a leadership role from the repository or from keyword hits.
            for item in ranked:
                if item.section=="project" and employer(item) in project_keys and re.match(
                    r"(?i)^(?:lead dev|lead developer|tech lead|chef de projet|responsable technique)\b",
                    item.text.partition(" — ")[2]):
                    add(item)
            extra=next((f for f in ranked if f.section in {"certification","training"} and tags(f)&wanted),None)
            if extra is not None: add(extra)
    for f in ranked:
        if len(selected)>=limit: break
        if limit>=12 and f.section=="experience" and f not in selected:
            anchors=[a for a in approved if a.section=="experience" and employer(a)==employer(f) and role_parts(a) is not None]
            if len(anchors)==1 and anchors[0] not in selected:
                if len(selected)+2>limit and anchors[0]!=f: continue
                add(anchors[0])
        add(f)
    matched=set().union(*(tags(f) for f in selected))
    return CVSelection(tuple(selected),tuple(sorted(wanted-matched)))
