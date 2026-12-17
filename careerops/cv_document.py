"""Versioned private documentary profile. JSON is validated, never read from Git for real users."""
from dataclasses import dataclass
import json
from careerops.cv_facts import Fact, select_facts

def _line(value,limit):
    if not isinstance(value,str) or not value.strip() or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError("Invalid documentary field")
    return value

@dataclass(frozen=True)
class DocumentProfile:
    version: int
    name: str
    headline: str
    contact: tuple[str,...]
    facts: tuple[Fact,...]
    approved: bool=False
    locale: str="fr"
    def __post_init__(self):
        if type(self.version) is not int or self.version<1 or type(self.approved) is not bool or self.locale!="fr":
            raise ValueError("Invalid document version, approval or locale")
        _line(self.name,100)
        _line(self.headline,150)
        if not isinstance(self.contact,tuple) or len(self.contact)>5:
            raise ValueError("Invalid contact lines")
        for value in self.contact: _line(value,150)
        if not isinstance(self.facts,tuple) or not self.facts or len(self.facts)>500 or any(not isinstance(f,Fact) for f in self.facts):
            raise ValueError("Invalid facts")
        if len({f.id for f in self.facts})!=len(self.facts):
            raise ValueError("Duplicate fact")
    def select(self,keywords,*,limit=14):
        if not self.approved:
            raise PermissionError("Documentary profile approval required")
        return select_facts(self.facts,keywords,limit=limit)

def load_document(raw):
    """The trusted operator supplies private JSON; never pass untrusted ad text here."""
    if not isinstance(raw,(str,bytes)) or len(raw)>1_000_000:
        raise ValueError("Invalid profile input")
    data=json.loads(raw)
    if not isinstance(data,dict) or set(data)!={"version","name","headline","contact","facts","approved","locale"}:
        raise ValueError("Invalid document keys")
    if not isinstance(data["contact"],list) or not isinstance(data["facts"],list):
        raise ValueError("Invalid document lists")
    facts=[]
    fields={"id","section","context","text","tags","evidence_ref","approved"}
    for row in data["facts"]:
        if not isinstance(row,dict) or set(row)!=fields or not isinstance(row["tags"],list):
            raise ValueError("Invalid fact record")
        facts.append(Fact(**dict(row,tags=tuple(row["tags"]))))
    return DocumentProfile(data["version"],data["name"],data["headline"],tuple(data["contact"]),tuple(facts),data["approved"],data["locale"])
