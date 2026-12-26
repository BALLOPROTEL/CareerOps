"""Entrypoint for the permanent, loopback-only isolated review zone.
Deployment must provision the isolated DB and private mounts independently.
No control changes, privilege grants, senders, or live database connection.
"""
import json
import os
from pathlib import Path
import re
import socket
import stat

from careerops.dashboard_snapshot import read_dashboard
from careerops.portal_feed import FeedInbox
from careerops.portal_vault import AgeCipher, ReviewVault
from careerops.review_portal import ReviewPortal, build_portal_server
from careerops.review_repository import make_review_scope, review_connection_factory
from careerops.review_runtime import runtime_guard
from uuid import UUID

ROOT=Path("/run/careerops-portal")
DB_ADDRESS="10.77.0.17"

def config_file(name, maximum):
    if name not in ("config.json","postgres-password","operator-password","postgres-ca.pem","age-identity.key"):
        raise ValueError("Invalid configuration name")
    fd=os.open(ROOT/name,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid()
                or stat.S_IMODE(info.st_mode)!=0o400 or info.st_nlink!=1
                or not os.fstatvfs(f.fileno()).f_flag & os.ST_RDONLY or not 0<info.st_size<=maximum):
            raise PermissionError("Trusted immutable credential required")
        data=f.read(maximum+1)
        if len(data)!=info.st_size:raise ValueError("Invalid credential")
        return data

def token(data):
    value=data.decode("ascii").removesuffix("\n")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}",value):
        raise ValueError("Invalid token")
    return value

def main():
    runtime_guard()
    # Stronger than lack of a default route: only the isolated loopback
    # interface exists. The clone's PostgreSQL address is assigned to lo.
    if {name for _,name in socket.if_nameindex()}!={"lo"}:
        raise PermissionError("Dedicated loopback-only network required")
    with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as probe:
        probe.bind((DB_ADDRESS,0))
    cfg=json.loads(config_file("config.json",4096))
    if (set(cfg)!={"tenant","collector_uid","recipient","origin"}
            or str(UUID(cfg["tenant"]))!=cfg["tenant"]
            or type(cfg["collector_uid"]) is not int or cfg["collector_uid"]<=0):
        raise ValueError("Invalid portal configuration")
    db=token(config_file("postgres-password",130)); web=token(config_file("operator-password",130))
    if db==web:raise PermissionError("Separate credentials required")
    config_file("postgres-ca.pem",65536); config_file("age-identity.key",4096)
    connect=review_connection_factory(DB_ADDRESS,ROOT/"postgres-ca.pem",db)
    scope=make_review_scope(connect,cfg["tenant"],expected_source=DB_ADDRESS)
    with scope() as repository:
        read_dashboard(repository)
    if not os.statvfs("/feeds").f_flag & os.ST_RDONLY:
        raise PermissionError("Public inbox must be a read-only mount")
    requests=Path("/requests").lstat()
    if (not stat.S_ISDIR(requests.st_mode) or requests.st_uid!=os.geteuid()
            or stat.S_IMODE(requests.st_mode)!=0o2750):
        raise PermissionError("Private refresh directory required")
    inbox=FeedInbox("/feeds/latest.json","/requests",cfg["collector_uid"])
    vault=ReviewVault("/vault",AgeCipher(cfg["recipient"],ROOT/"age-identity.key"))
    portal=ReviewPortal(scope,inbox,vault)
    with build_portal_server(portal,web,port=8766,origin=cfg["origin"]) as server:
        server.serve_forever()

if __name__=="__main__":
    try:main()
    except Exception:
        print("CareerOps private review portal refused startup",flush=True)
        raise SystemExit(1) from None
