"""Public posting API only, bounded complete search pages + deterministic detail shortlist.

No applicant inputs, credentials, POST, redirects, externally supplied URLs or
live database access. A separate restricted worker owns its evidence file.
"""
import base64
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.client import HTTPSConnection, HTTPException
from ipaddress import ip_address
import json
import re
import socket
import time
import unicodedata
from urllib.parse import urlencode, urlsplit

from careerops.lever_public import unique_pairs, invalid_constant

HOST="api.smartrecruiters.com"
JOB_HOST="jobs.smartrecruiters.com"
SOURCES={"SopraSteria1":"Sopra Steria","Inetum2":"Inetum","Devoteam":"Devoteam","Talan":"Talan"}
QUERIES=("production applicative","DevOps")
PAGE_LIMIT=50
MAX_SEARCH=500
MAX_DETAILS=12
MAX_RESPONSE=512*1024
MAX_SNAPSHOT=2*1024*1024
MAX_FEED=24*1024*1024
VERIFIED_ON="2026-12-28"
PERMANENT={"permanent","prop_toe_perm"}
TARGET=re.compile(r"\b(devops|sre|site reliability|production|exploitation|platform engineer|ingenieur cloud|cloud engineer|it ops|itops|devsecops|observabilite)\b")
EXCLUDED=re.compile(r"\b(senior|lead|staff|principal|manager|architecte|architect|expert|experimente|confirme|stage|alternance|freelance)\b")

def require(ok,reason):
    if not ok: raise ValueError(reason)

def normalized(value):
    return "".join(c for c in unicodedata.normalize("NFKD",str(value).casefold()) if not unicodedata.combining(c))

def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def digest(raw):return sha256(raw).hexdigest()

def stamp():return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def timevalue(value):
    require(type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",value),"timestamp")
    return datetime.fromisoformat(value)

def public_ipv4(value):
    ip=ip_address(value)
    require(ip.version==4 and ip.is_global and not ip.is_multicast and not ip.is_reserved,"public IPv4 required")
    return str(ip)

def decode(raw):
    require(type(raw) is bytes and 0<len(raw)<=MAX_RESPONSE,"response size")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique_pairs,parse_constant=invalid_constant)

def list_path(company,query,offset):
    require(company in SOURCES and query in QUERIES and type(offset) is int and 0<=offset<=MAX_SEARCH,"query scope")
    return "/v1/companies/"+company+"/postings?"+urlencode({"destination":"PUBLIC","country":"fr","q":query,"limit":PAGE_LIMIT,"offset":offset})

def detail_path(company,identity):
    require(company in SOURCES and type(identity) is str and re.fullmatch(r"[0-9]{1,30}",identity),"detail scope")
    return "/v1/companies/"+company+"/postings/"+identity

def object_field(row,key):
    value=row.get(key)
    require(type(value) is dict,"invalid "+key)
    return value

def identity_fields(company,row):
    require(type(row) is dict,"row")
    identity=row.get("id")
    detail_path(company,identity)
    require(object_field(row,"company").get("identifier")==company and row.get("visibility")=="PUBLIC","company or visibility")
    location=object_field(row,"location")
    require(location.get("country")=="fr","outside France")
    title=row.get("name"); city=location.get("city")
    require(type(title) is str and 0<len(title.strip())<=250 and type(city) is str and 0<len(city.strip())<=250,"title or city")
    contract=object_field(row,"typeOfEmployment").get("id","")
    require(type(contract) is str and len(contract)<=80,"contract")
    level=object_field(row,"experienceLevel").get("id","")
    require(type(level) is str and len(level)<=80,"level")
    ref=row.get("refNumber","") or ""
    require(type(ref) is str and len(ref)<=250,"reference")
    return (identity,title.strip(),city.strip(),contract,level,ref)

def parse_page(company,raw,offset):
    value=decode(raw)
    require(type(value) is dict and type(value.get("offset")) is int and value["offset"]==offset
            and type(value.get("limit")) is int and value["limit"]==PAGE_LIMIT
            and type(value.get("totalFound")) is int and 0<=value["totalFound"]<=MAX_SEARCH,"pagination metadata")
    rows=value.get("content")
    total=value["totalFound"]
    require(type(rows) is list and offset<=total and len(rows)==min(PAGE_LIMIT,total-offset),"incomplete page")
    seen=set()
    for row in rows:
        identity=identity_fields(company,row)[0]
        require(identity not in seen,"duplicate page identity")
        seen.add(identity)
    return rows,total

def shortlist(company,rows):
    """Explicit, deterministic at-most-12 shortlist from complete searches.

    The raw list pages remain available to independently recompute the shortlist.
    No employer profile, applicant data or inference of applicant experience.
    """
    seen={}
    for row in rows:
        fields=identity_fields(company,row)
        ident,title,city,contract,level,_=fields
        if ident in seen:
            require(seen[ident]==fields,"inconsistent duplicate posting")
        seen[ident]=fields
    candidates=[]
    cities={"rennes":0,"nantes":1,"paris":2}
    for fields in seen.values():
        ident,title,city,contract,level,_=fields
        role=normalized(title)
        if contract not in PERMANENT or level in {"director","executive","internship","mid_senior_level"} or not TARGET.search(role) or EXCLUDED.search(role):
            continue
        candidates.append((cities.get(normalized(city),3),0 if re.search(r"\b(production|exploitation)\b",role) else 1,ident,fields))
    return [x[3] for x in sorted(candidates)[:MAX_DETAILS]]

def parse_detail(company,raw,expected):
    row=decode(raw)
    require(identity_fields(company,row)==expected and row.get("active") is True,"posting changed or inactive")
    ident,title,city,contract,level,ref=expected
    sections=object_field(row,"jobAd").get("sections")
    require(type(sections) is dict,"missing description")
    texts=[]
    for field in ("jobDescription","qualifications"):
        section=sections.get(field,{})
        value=section.get("text") if isinstance(section,dict) else None
        require(type(value) is str and 0<len(value.strip())<=75000,"missing or oversized job text")
        texts.append(value)
    url=row.get("postingUrl")
    require(type(url) is str and 0<len(url)<=2000 and all(33<=ord(c)<127 for c in url),"posting URL")
    u=urlsplit(url)
    require(u.scheme=="https" and u.netloc==JOB_HOST and not u.query and not u.fragment
            and re.fullmatch(r"/"+re.escape(company)+r"/"+re.escape(ident)+r"(?:-[A-Za-z0-9_-]+)?",u.path),"untrusted posting URL")
    return {"id":ident,"name":title,"url":url,
            "description":"\n".join(texts),"location":city+", France","contract":"CDI","reference":ref}

def snapshot(company,rows,observed):
    raw=encode({"version":1,"source":"smartrecruiters:global:"+company.lower(),"observed_at":observed,"payload":rows})
    require(len(raw)<=MAX_SNAPSHOT,"snapshot size")
    return raw

def catalog(company):
    require(company in SOURCES,"company")
    return encode({"version":1,"sources":[{"provider":"smartrecruiters","slug":company,"employer":SOURCES[company],"region":"global",
        "allowed_hosts":[JOB_HOST],"careers_url":"https://careers.smartrecruiters.com/"+company,
        "board_url":"https://"+JOB_HOST+"/"+company,"verified_on":VERIFIED_ON,"enabled":True}]})

class FixedHTTPS(HTTPSConnection):
    def __init__(self,address,context):
        super().__init__(HOST,port=443,timeout=12,context=context)
        self.address=public_ipv4(address);self.context=context
    def connect(self):
        sock=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
        try:
            sock.settimeout(12);sock.connect((self.address,443))
            self.sock=self.context.wrap_socket(sock,server_hostname=HOST)
        except BaseException:
            sock.close();raise

def fetch(path,address,context):
    conn=FixedHTTPS(address,context)
    try:
        conn.request("GET",path,headers={"Host":HOST,"Accept":"application/json","Accept-Encoding":"identity","Connection":"close","User-Agent":"CareerOps-public-research/1"})
        with conn.getresponse() as r:
            require(r.status==200,"HTTP non-200")
            require(r.getheader("Content-Type","").split(";",1)[0].strip().lower()=="application/json","non-JSON")
            require(r.getheader("Content-Encoding","identity").lower()=="identity","encoding")
            lengths=r.headers.get_all("Content-Length") or []
            transfer=r.headers.get_all("Transfer-Encoding") or []
            require(len(lengths)<=1 and len(transfer)<=1 and not (lengths and transfer),"ambiguous HTTP size")
            if lengths:require(lengths[0].isdigit() and 0<int(lengths[0])<=MAX_RESPONSE,"HTTP size")
            if transfer:require(transfer==["chunked"],"transfer encoding")
            raw=r.read(MAX_RESPONSE+1)
            require(0<len(raw)<=MAX_RESPONSE and (not lengths or len(raw)==int(lengths[0])),"response size")
            return raw
    finally:
        conn.close()

def evidence(path,raw):
    return {"path":path,"payload":base64.b64encode(raw).decode("ascii"),"sha256":digest(raw),"observed_at":stamp()}

def evidence_bytes(row,path):
    require(type(row) is dict and set(row)=={"path","payload","sha256","observed_at"} and row["path"]==path,"receipt query")
    raw=base64.b64decode(row["payload"],validate=True)
    require(0<len(raw)<=MAX_RESPONSE and digest(raw)==row["sha256"],"receipt digest")
    timevalue(row["observed_at"])
    return raw

def collect_company(company,address,context):
    pages=[];all_rows=[]
    for query in QUERIES:
        offset=0;total=None;seen=set()
        while total is None or offset<total:
            path=list_path(company,query,offset)
            raw=fetch(path,address,context); receipt=evidence(path,raw)
            rows,count=parse_page(company,raw,offset)
            require(total is None or total==count,"changing search total")
            total=count
            for row in rows:
                ident=row["id"];require(ident not in seen,"duplicate in search");seen.add(ident)
            pages.append(receipt);all_rows.extend(rows)
            offset+=len(rows)
            time.sleep(.15)
    detail_receipts=[];results=[]
    for entry in shortlist(company,all_rows):
        path=detail_path(company,entry[0])
        raw=fetch(path,address,context)
        detail_receipts.append(evidence(path,raw));results.append(parse_detail(company,raw,entry))
        time.sleep(.15)
    observed=pages[0]["observed_at"];raw=snapshot(company,results,observed)
    return {"snapshot":base64.b64encode(raw).decode("ascii"),"sha256":digest(raw),"count":len(results),
            "observed_at":observed,"pages":pages,"details":detail_receipts,
            "proof":{"host":HOST,"allowed_ipv4":public_ipv4(address),"negative_control":True,"tls_verified":True,"verified_at":stamp()}}

def verify_source(company,item,now):
    from careerops.discovery import Board
    from careerops.review_sources import load_review_snapshot
    require(company in SOURCES and type(item) is dict and set(item)=={"snapshot","sha256","count","observed_at","pages","details","proof"},"evidence envelope")
    proof=item["proof"]
    require(type(proof) is dict and set(proof)=={"host","allowed_ipv4","negative_control","tls_verified","verified_at"} and proof["host"]==HOST
            and proof["negative_control"] is True and proof["tls_verified"] is True,"network evidence")
    public_ipv4(proof["allowed_ipv4"])
    pages=item["pages"];details=item["details"]
    require(type(pages) is list and 2<=len(pages)<=2*((MAX_SEARCH+PAGE_LIMIT-1)//PAGE_LIMIT) and type(details) is list and len(details)<=MAX_DETAILS,"receipt counts")
    all_rows=[];times=[];ix=0
    for query in QUERIES:
        offset=0;total=None;seen=set()
        while total is None or offset<total:
            require(ix<len(pages),"missing search page")
            p=pages[ix];ix+=1
            rows,count=parse_page(company,evidence_bytes(p,list_path(company,query,offset)),offset)
            require(total is None or total==count,"inconsistent total")
            total=count
            for row in rows:
                ident=row["id"];require(ident not in seen,"duplicate in search");seen.add(ident)
            all_rows.extend(rows);offset+=len(rows);times.append(timevalue(p["observed_at"]))
    require(ix==len(pages),"unexpected search pages")
    chosen=shortlist(company,all_rows)
    require(len(chosen)==len(details),"incomplete detail shortlist")
    results=[]
    for entry,p in zip(chosen,details):
        results.append(parse_detail(company,evidence_bytes(p,detail_path(company,entry[0])),entry));times.append(timevalue(p["observed_at"]))
    observed=timevalue(item["observed_at"]); proof_time=timevalue(proof["verified_at"])
    require(times==sorted(times) and observed==times[0] and times[-1]<=proof_time<=now
            and timedelta(0)<=now-observed<=timedelta(hours=24),"stale or reordered evidence")
    raw=base64.b64decode(item["snapshot"],validate=True)
    require(type(item["count"]) is int and item["count"]==len(results) and snapshot(company,results,item["observed_at"])==raw and digest(raw)==item["sha256"],"snapshot mismatch")
    board=Board("smartrecruiters",company,SOURCES[company],(JOB_HOST,))
    return (catalog(company),raw),load_review_snapshot(raw,expected_sha256=item["sha256"],approved_boards=[board],now=now)
