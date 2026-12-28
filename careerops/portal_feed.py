"""Public-only feed worker and independent validation of its complete receipts.

The worker runs under a separate UID with an enforced outbound IP allowlist.
The web process cannot modify the feed or egress verdict. No applicant input,
DB connection, external POST, or automatic operator approval.
"""
import argparse
from base64 import b64decode, b64encode
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from ipaddress import ip_address
import errno
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
from urllib.parse import parse_qs,urlsplit
from uuid import uuid4

from careerops import lever_public as lever
from careerops import smartrecruiters_public as smart
from careerops.discovery import Board
from careerops.review_sources import load_review_snapshot, decode_review_json

MAX_FEED_FILE = 24 * 1024 * 1024
CAREERS = {
    "theodo": "https://www.theodo.com/carriere",
    "sfeir": "https://www.sfeir.com/carrieres/offres-emploi/",
    "scaleway": "https://www.scaleway.com/fr/carrieres/",
    "margo-group": "https://www.margo.com/nous-rejoindre/",
}
VERIFIED_ON = "2026-12-26"

def encode(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def stamp(now=None):
    return (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")

def digest(raw):
    return sha256(raw).hexdigest()

def timevalue(value):
    if not isinstance(value,str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",value):
        raise ValueError("Invalid source time")
    return datetime.fromisoformat(value)

def catalog(slug):
    return encode({"version":1,"sources":[{
        "provider":"lever","slug":slug,"employer":dict(lever.SOURCES)[slug],"region":"global",
        "allowed_hosts":["jobs.lever.co"],"careers_url":CAREERS[slug],
        "board_url":"https://jobs.lever.co/"+slug,"verified_on":VERIFIED_ON,"enabled":True
    }]})

def public_ipv4(value):
    ip=ip_address(value)
    if ip.version!=4 or not ip.is_global or ip.is_multicast or ip.is_reserved:
        raise ValueError("Public IPv4 required")
    return str(ip)

def probe_and_collect(public_ip, negative_port):
    """Must be run in the actual qualified collector unit, not in portal."""
    addr=public_ipv4(public_ip)
    if type(negative_port) is not int or not 1<=negative_port<=65535:
        raise ValueError("Invalid negative control")
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        s.settimeout(3)
        try:
            s.connect(("127.0.0.1",negative_port))
        except (TimeoutError,PermissionError):
            pass
        except OSError as exc:
            if exc.errno not in (errno.EACCES,errno.EPERM,errno.ETIMEDOUT):
                raise PermissionError("Negative control inconclusive") from None
        else:
            raise PermissionError("Collector egress deny not enforced")
    resolved=[(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP,(addr,443))]
    context=lever.tls_context()
    with lever.connect_tls(resolved,context):
        pass
    results={}; errors={}
    for slug,_ in lever.SOURCES:
        try:
            snapshot,count,observed,pages=lever.fetch(slug,resolved,context)
            results[slug]={
                "snapshot":b64encode(snapshot).decode("ascii"),
                "sha256":digest(snapshot),"count":count,"observed_at":observed,
                "pages":[{"query":query,"observed_at":received,"count":n,
                          "sha256":digest(payload),"payload":b64encode(payload).decode("ascii")}
                         for query,received,payload,n in pages],
                "proof":{"host":lever.HOST,"allowed_ipv4":addr,"negative_control":True,
                         "tls_verified":True,"verified_at":stamp()}
            }
        except (OSError,ValueError,RecursionError,lever.HTTPException) as exc:
            # Do not publish an incomplete board or response body. Other boards
            # remain independently reviewable; no automatic retry of all boards.
            errors[slug]=type(exc).__name__
    return results,errors

def verify_source(slug,item,now):
    if slug not in CAREERS or not isinstance(item,dict):
        raise ValueError("Unknown board")
    expected={"snapshot","sha256","count","observed_at","pages","proof"}
    if set(item)!=expected:
        raise ValueError("Invalid source evidence")
    raw=b64decode(item["snapshot"],validate=True)
    if not 0<len(raw)<=lever.MAX_BYTES or digest(raw)!=item["sha256"]:
        raise PermissionError("Invalid snapshot digest")
    proof=item["proof"]
    if (set(proof)!={"host","allowed_ipv4","negative_control","tls_verified","verified_at"}
            or proof["host"]!=lever.HOST or proof["negative_control"] is not True
            or proof["tls_verified"] is not True):
        raise PermissionError("Network evidence absent")
    public_ipv4(proof["allowed_ipv4"])
    pages=item["pages"]; key,values=lever.FILTERS[slug]
    if not isinstance(pages,list) or not 1<=len(pages)<=lever.MAX_REQUESTS_PER_SOURCE:
        raise ValueError("Invalid page count")
    rows=[]; stamps=[]; seen=set(); total=0
    for i,page in enumerate(pages):
        if set(page)!={"query","observed_at","count","sha256","payload"}:
            raise ValueError("Invalid page evidence")
        payload=b64decode(page["payload"],validate=True)
        total+=len(payload)
        if total>lever.MAX_BYTES or digest(payload)!=page["sha256"]:
            raise PermissionError("Page integrity failure")
        url=urlsplit(page["query"]); params=parse_qs(url.query)
        if (url.scheme or url.netloc or url.fragment or url.path!="/v0/postings/"+slug
                or set(params)!={"mode",key,"skip","limit"} or params["mode"]!=["json"]
                or params[key]!=list(values) or params["skip"]!=[str(len(rows))]
                or len(params["limit"])!=1):
            raise PermissionError("Unapproved source query")
        limit=int(params["limit"][0])
        if not 1<=limit<=lever.PAGE_LIMIT:
            raise ValueError("Invalid page limit")
        decoded=lever.decode_page(slug,payload,limit)
        if len(decoded)!=page["count"] or bool(decoded)!=(i<len(pages)-1):
            raise PermissionError("Incomplete source")
        for r in decoded:
            identity=str(r["id"])
            if identity in seen:
                raise PermissionError("Duplicate source identity")
            seen.add(identity)
        rows.extend(decoded); stamps.append(timevalue(page["observed_at"]))
    observed=timevalue(item["observed_at"])
    proof_time=timevalue(proof["verified_at"])
    if (stamps!=sorted(stamps) or observed!=stamps[0] or not stamps[-1]<=proof_time<=now
            or not timedelta(0)<=now-observed<=timedelta(hours=24)
            or len(rows)!=item["count"] or len(rows)>lever.MAX_OFFERS
            or raw!=lever.encode_snapshot(slug,rows,item["observed_at"])):
        raise PermissionError("Snapshot stale, partial or inconsistent")
    board=Board("lever",slug,dict(lever.SOURCES)[slug],("jobs.lever.co",))
    snapshot=load_review_snapshot(raw,expected_sha256=item["sha256"],approved_boards=[board],now=now)
    return (catalog(slug),raw), snapshot

def _read(path,owner,maximum,mode):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=owner
                or stat.S_IMODE(info.st_mode)!=mode or info.st_nlink!=1
                or not 0<info.st_size<=maximum):
            raise PermissionError("Untrusted collector file")
        data=f.read(maximum+1)
        if len(data)!=info.st_size:
            raise ValueError("Invalid collector file size")
        return data

def _atomic(path,raw,mode):
    tmp=path.parent/(".pending-"+uuid4().hex)
    try:
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
        with os.fdopen(fd,"wb") as out:
            os.fchmod(out.fileno(),mode)
            out.write(raw); out.flush(); os.fsync(out.fileno())
        os.replace(tmp,path)
        fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try: os.fsync(fd)
        finally: os.close(fd)
    finally:
        tmp.unlink(missing_ok=True)

class FeedInbox:
    """Fixed read-only collector inbox, separate write-only refresh request."""
    def __init__(self, path, request_dir, collector_uid):
        self.path=Path(path); self.request_dir=Path(request_dir); self.uid=collector_uid
        if not self.path.is_absolute() or not self.request_dir.is_absolute() or collector_uid==os.geteuid():
            raise PermissionError("Separate collector identity required")

    def refresh(self):
        data=encode({"request":uuid4().hex,"requested_at":stamp()})
        _atomic(self.request_dir/"refresh.json",data,0o640)

    def _read_lot(self,path,companies,verify,now,optional=False):
        try:
            raw=_read(path,self.uid,MAX_FEED_FILE,0o640)
        except FileNotFoundError:
            return {},{},{} if optional else {"collecteur":"Aucune collecte disponible"}
        lot=decode_review_json(raw,limit=MAX_FEED_FILE)
        if set(lot)!={"sources","errors","request"} or not isinstance(lot["sources"],dict) or not isinstance(lot["errors"],dict):
            raise ValueError("Invalid collector result")
        inputs={}; snapshots={}; errors={}
        for slug in companies:
            if slug in lot["errors"]:
                errors[slug]="Dernière collecte en échec; vérifier la fraîcheur"
            if slug not in lot["sources"]:
                continue
            try:
                pair,snapshot=verify(slug,lot["sources"][slug],now)
                inputs[slug]=pair; snapshots[slug]=snapshot
            except (ValueError,PermissionError,TypeError,KeyError,AttributeError,RecursionError):
                errors[slug]="Source périmée ou non vérifiable"
        return inputs,snapshots,errors

    def read(self,now):
        inputs,snapshots,errors=self._read_lot(self.path,CAREERS,verify_source,now)
        # Separate fixed file, same existing unprivileged collector identity;
        # absence of the optional worker never breaks the Lever service.
        try:
            extra,other,notices=self._read_lot(self.path.with_name("latest-smartrecruiters.json"),smart.SOURCES,smart.verify_source,now,optional=True)
            inputs.update(extra);snapshots.update(other);errors.update(notices)
        except (ValueError,PermissionError,TypeError,KeyError,AttributeError,RecursionError):
            errors["smartrecruiters"]="Collecte SmartRecruiters invalide"
        if sum(len(s.offers_at(now)) for s in snapshots.values())>500:
            raise ValueError("Combined source limit exceeded")
        return inputs,snapshots,errors

def collect_once(inbox,request,portal_uid,public_ip,negative_port):
    """Run by a distinct, root-configured systemd service. Keep prior complete
    snapshots if one new source fails; freshness is rechecked by the portal."""
    if os.geteuid()==0 or portal_uid==os.geteuid():
        raise PermissionError("Separate unprivileged collector required")
    try:
        wanted=json.loads(_read(request,portal_uid,1024,0o640))
    except FileNotFoundError:
        return
    if set(wanted)!={"request","requested_at"} or not re.fullmatch(r"[a-f0-9]{32}",wanted["request"]):
        raise ValueError("Invalid refresh request")
    age=datetime.now(timezone.utc)-timevalue(wanted["requested_at"])
    if not timedelta(0)<=age<=timedelta(minutes=30):
        return
    try:
        old=json.loads(_read(inbox,os.geteuid(),MAX_FEED_FILE,0o640))
    except FileNotFoundError:
        old={"sources":{},"request":None}
    if wanted["request"]==old["request"]:
        return
    def deadline(*_):
        raise lever.ReceiptDeadline("Collection deadline")
    previous=signal.signal(signal.SIGALRM,deadline)
    signal.alarm(300)
    try:
        results,errors=probe_and_collect(public_ip,negative_port)
    except (OSError,ValueError,PermissionError,lever.ReceiptDeadline):
        results={}; errors={slug:"EgressRefused" for slug in CAREERS}
    finally:
        signal.alarm(0); signal.signal(signal.SIGALRM,previous)
    sources=old["sources"]
    sources.update(results)
    payload=encode({"sources":sources,"errors":errors,"request":wanted["request"]})
    if len(payload)>MAX_FEED_FILE:
        raise ValueError("Source file limit exceeded")
    _atomic(inbox,payload,0o640)

def main():
    parser=argparse.ArgumentParser(description="CareerOps public-only collector")
    parser.add_argument("--public-ip",required=True,type=public_ipv4)
    args=parser.parse_args()
    # The privileged unit defines these paths and identities, not the caller.
    # No CLI input can select a file, an owner, or the negative-control target.
    collect_once(Path("/var/lib/careerops-review/feeds/latest.json"),
                 Path("/var/lib/careerops-review/requests/refresh.json"),
                 10002,args.public_ip,8765)

if __name__=="__main__":
    main()
