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
    ranked=sorted(approved,key=lambda f:(-len(tags(f)&wanted),SECTIONS.index(f.section),f.id))
    # Preserve education and experience if available, regardless of keyword overlap.
    selected=[]
    for section in ("experience","education"):
        if len(selected)>=limit: break
        item=next((f for f in ranked if f.section==section),None)
        if item: selected.append(item)
    # For a full CV, reserve space for career breadth before keyword ranking.
    # A shared, explicit employer prefix is used only when present in the source.
    def employer(f):
        return f.text.partition(" — ")[0] if " — " in f.text else f.id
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
        for f in [f for f in approved if f.section=="education"][:4]:
            add(f)
        # Keep at least one relevant technical project and skills entry.
        for section in ("project","skill"):
            item=next((f for f in ranked if f.section==section),None)
            if item is not None: add(item)
    for f in ranked:
        if len(selected)>=limit: break
        add(f)
    matched=set().union(*(tags(f) for f in selected))
    return CVSelection(tuple(selected),tuple(sorted(wanted-matched)))
