"""J03 offline qualification. No HTTP, credentials, application or external effects."""
from dataclasses import dataclass
from html import unescape
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit
from careerops.domain import _normalise, offer_key

class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in {"script","style"}: self.hidden+=1
        self.parts.append(" ")
    def handle_endtag(self,tag):
        if tag in {"script","style"} and self.hidden: self.hidden-=1
        self.parts.append(" ")
    def handle_data(self,data):
        if not self.hidden: self.parts.append(data)

def plain(value):
    parser=_Text()
    parser.feed(unescape(str(value or "")[:100_000]))
    parser.close()
    return " ".join("".join(parser.parts).split())

def field(value,limit=250):
    if not isinstance(value,str) or not value.strip() or len(value)>limit:
        raise ValueError("Invalid required field")
    return value.strip()

@dataclass(frozen=True)
class Board:
    provider: str
    slug: str
    employer: str
    allowed_hosts: tuple[str,...]
    region: str="global"
    def __post_init__(self):
        if self.provider not in {"greenhouse","lever","smartrecruiters"} or not re.fullmatch(r"[a-zA-Z0-9_-]{1,70}",self.slug):
            raise ValueError("Invalid board")
        field(self.employer)
        if self.region not in {"global","eu"} or (self.provider in {"greenhouse","smartrecruiters"} and self.region!="global"):
            raise ValueError("Invalid region")
        if not self.allowed_hosts or any(not re.fullmatch(r"[a-z0-9.-]+",h) for h in self.allowed_hosts):
            raise ValueError("Explicit trusted job-link hosts required")
    @property
    def source(self):
        return f"{self.provider}:{self.region}:{self.slug.lower()}"
    @property
    def feed_url(self):
        if self.provider=="greenhouse":
            return f"https://boards-api.greenhouse.io/v1/boards/{self.slug}/jobs?content=true"
        if self.provider=="smartrecruiters":
            return f"https://api.smartrecruiters.com/v1/companies/{self.slug}/postings?destination=PUBLIC&country=fr"
        host="api.eu.lever.co" if self.region=="eu" else "api.lever.co"
        return f"https://{host}/v0/postings/{self.slug}?mode=json"

@dataclass(frozen=True)
class Offer:
    source: str
    external_id: str
    employer: str
    title: str
    url: str
    description: str
    location: str=""
    contract: str=""
    reference: str=""
    def canonical_key(self,tenant_id):
        return offer_key(tenant_id,self.employer,self.title,self.reference)

def _url(value,board):
    value=field(value,2000)
    if any(ord(c)<33 or ord(c)==127 for c in value) or "\\" in value:
        raise ValueError("Invalid job URL")
    u=urlsplit(value)
    if u.scheme!="https" or u.hostname not in board.allowed_hosts or u.username or u.password or u.port not in (None,443):
        raise ValueError("Untrusted job URL")
    return value

def parse_feed(board,payload):
    """Parse an already acquired authorized JSON feed, fail closed on invalid rows."""
    rows=payload.get("jobs") if board.provider=="greenhouse" and isinstance(payload,dict) else payload
    if not isinstance(rows,list) or len(rows)>5000:
        raise ValueError("Invalid or oversized feed")
    seen=set()
    offers=[]
    for row in rows:
        if not isinstance(row,dict): raise ValueError("Invalid job row")
        raw_id=row.get("id")
        if isinstance(raw_id,bool) or not isinstance(raw_id,(str,int)):
            raise ValueError("Invalid job ID")
        external=field(str(raw_id),500)
        if external in seen: raise ValueError("Duplicate source ID in feed")
        seen.add(external)
        if board.provider=="greenhouse":
            loc=row.get("location") or {}
            if not isinstance(loc,dict): raise ValueError("Invalid location")
            title=field(row.get("title"))
            url=_url(row.get("absolute_url"),board)
            description=plain(row.get("content"))
            location=plain(loc.get("name"))
            # Provider ID is not a verified employer requisition reference.
            reference=row.get("requisition_id") or ""
            if not isinstance(reference,str): reference=str(reference)
            if len(reference)>250: raise ValueError("Invalid requisition reference")
            contract=""
        elif board.provider=="smartrecruiters":
            title=field(row.get("name"))
            url=_url(row.get("url"),board)
            u=urlsplit(url)
            if (not re.fullmatch(r"[0-9]{1,30}",external)
                    or not re.fullmatch(r"/"+re.escape(board.slug)+r"/"+re.escape(external)+r"(?:-[A-Za-z0-9_-]+)?",u.path)
                    or u.netloc!="jobs.smartrecruiters.com" or u.query or u.fragment):
                raise ValueError("Untrusted SmartRecruiters posting link")
            description=plain(row.get("description"))
            location=field(row.get("location"))
            contract=field(row.get("contract"))
            reference=row.get("reference","")
            if not isinstance(reference,str) or len(reference)>250:
                raise ValueError("Invalid requisition reference")
        else:
            cat=row.get("categories") or {}
            if not isinstance(cat,dict): raise ValueError("Invalid categories")
            title=field(row.get("text"))
            url=_url(row.get("hostedUrl"),board)
            description=plain(row.get("descriptionPlain") or row.get("description"))
            location=plain(cat.get("location"))
            contract=plain(cat.get("commitment"))
            reference=""
        offers.append(Offer(board.source,external,board.employer,title,url,description,location,contract,reference))
    return offers

def _contains(text,term):
    return re.search(r"(?<!\w)"+re.escape(_normalise(term))+r"(?!\w)",text) is not None

@dataclass(frozen=True)
class Qualification:
    score: int
    decision: str
    reasons: tuple[str,...]
    matched_skills: tuple[str,...]

def qualify(offer,profile):
    """Explainable ranking only. Absence of evidence is not a fact about the candidate."""
    title=_normalise(offer.title)
    body=_normalise(offer.description)
    contract=_normalise(offer.contract)
    location=_normalise(offer.location)
    reasons=[]
    score=0
    role_terms=("devops","cloud","sre","site reliability","platform engineer","devsecops","infrastructure","production it","production support","observability","observabilité","ci/cd","automatisation",
                "it ops","itops","production applicative","production informatique",
                "ingénieur de production","ingénieur production","analyste de production",
                "exploitation informatique","exploitation applicative","ingénieur exploitation",
                "ingénieur d'exploitation","ingénieur d’exploitation","analyste d'exploitation",
                "analyste d’exploitation","pilote d'exploitation","pilote d’exploitation")
    target=any(_contains(title,t) for t in role_terms) or any(_contains(title,t) for t in profile.get("target_roles",[]) if t.strip())
    if target: score+=45; reasons.append("target_role")
    # A project skill may match the keyword, but its original qualification is preserved.
    def skill_term(skill):
        return re.sub(r"\s*\(projet\)$","",skill,flags=re.IGNORECASE).strip()
    matched=tuple(sorted({s for s in profile.get("skills",[]) if skill_term(s) and _contains(title+" "+body,skill_term(s))},key=str.casefold))
    score+=min(25,len(matched)*5)
    if matched: reasons.append("documented_skill_overlap")
    if any(_contains(title+" "+body,t) for t in ("junior","graduate","entry level","débutant","jeune diplômé")):
        score+=15; reasons.append("junior_signal")
    if any(_contains(contract+" "+title,t) for t in ("cdi","permanent","graduate program","graduate programme","full-time")):
        score+=10; reasons.append("contract_signal")
    if any(_contains(location,t) for t in ("france","paris","île-de-france","ile-de-france","rennes","nantes","lyon","lille","bordeaux","toulouse")):
        score+=5; reasons.append("france_signal")
    else: reasons.append("location_review")
    review=any(_contains(title+" "+contract,t) for t in ("senior","lead","principal","staff","internship","stage","alternance","apprenticeship","freelance"))
    if review: reasons.append("seniority_or_contract_review")
    # Start date never excludes: candidate negotiates actual availability.
    reasons.append("availability_not_a_filter")
    decision="review" if review or not target or "location_review" in reasons else "priority" if score>=60 else "review"
    return Qualification(score,decision,tuple(reasons),matched)

def rank(offers,profile):
    return sorted(((o,qualify(o,profile)) for o in offers),key=lambda p:(p[1].decision!="priority",-p[1].score,p[0].source,p[0].external_id))
