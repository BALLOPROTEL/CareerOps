"""One fixed read-only worker; no incoming network requests or profile access."""
import argparse
from datetime import datetime, timedelta, timezone
import errno
from pathlib import Path
import json
import os
import re
import signal
import socket

from careerops import smartrecruiters_public as sr
from careerops.lever_public import tls_context
from careerops.portal_feed import _atomic,_read

REQUEST=Path("/var/lib/careerops-review/requests/refresh.json")
INBOX=Path("/var/lib/careerops-review/feeds/latest-smartrecruiters.json")
PORTAL_UID=10002

def check_egress(address):
    # The real original dashboard listens locally: failure must be an explicit
    # network denial, not absence of a local listener.
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
        s.settimeout(3)
        try:s.connect(("127.0.0.1",8765))
        except (TimeoutError,PermissionError):pass
        except OSError as exc:
            if exc.errno not in (errno.EACCES,errno.EPERM,errno.ETIMEDOUT):
                raise PermissionError("Negative control inconclusive") from None
        else:raise PermissionError("Negative control failed")
    context=tls_context()
    conn=sr.FixedHTTPS(address,context)
    try:conn.connect()
    finally:conn.close()
    return context

class Deadline(Exception):pass

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-ip",type=sr.public_ipv4,required=True)
    args=parser.parse_args()
    if os.geteuid() in (0,PORTAL_UID):raise PermissionError("Separate collector UID required")
    try:wanted=json.loads(_read(REQUEST,PORTAL_UID,1024,0o640))
    except FileNotFoundError:return
    if set(wanted)!={"request","requested_at"} or not re.fullmatch(r"[a-f0-9]{32}",wanted["request"]):
        raise ValueError("Invalid request")
    age=datetime.now(timezone.utc)-sr.timevalue(wanted["requested_at"])
    if not timedelta(0)<=age<=timedelta(minutes=30):return
    try:old=json.loads(_read(INBOX,os.geteuid(),sr.MAX_FEED,0o640))
    except FileNotFoundError:old={"sources":{},"request":None}
    if wanted["request"]==old["request"]:return
    def deadline(*_):raise Deadline("Public collection deadline")
    previous=signal.signal(signal.SIGALRM,deadline)
    signal.alarm(300);results={};errors={}
    try:
        context=check_egress(args.public_ip)
        for company in sr.SOURCES:
            try:results[company]=sr.collect_company(company,args.public_ip,context)
            except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError,sr.HTTPException) as exc:errors[company]=type(exc).__name__
    except (OSError,ValueError,PermissionError,Deadline):
        errors.update({company:"CollectionRefused" for company in sr.SOURCES if company not in results})
    finally:
        signal.alarm(0);signal.signal(signal.SIGALRM,previous)
    sources={company:old["sources"][company] for company in sr.SOURCES if company in old["sources"]}
    sources.update(results)
    payload=sr.encode({"sources":sources,"errors":errors,"request":wanted["request"]})
    if len(payload)>sr.MAX_FEED:raise ValueError("Feed limit")
    _atomic(INBOX,payload,0o640)
    print("SMARTRECRUITERS_COLLECTION",len(results),sum(x["count"] for x in results.values()),flush=True)
if __name__=="__main__":main()
