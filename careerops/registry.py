"""Read-only candidate source registry. Checked-in sources are disabled.
Verification of employer-to-board link is not permission to automate access.
"""
from dataclasses import dataclass
from datetime import date
import json
from urllib.parse import urlsplit
from careerops.discovery import Board

@dataclass(frozen=True)
class Source:
    board: Board
    careers_url: str
    board_url: str
    verified_on: date
    enabled: bool

def _https(url):
    if not isinstance(url,str) or not url or any(ord(c)<33 or ord(c)==127 for c in url) or "\\" in url:
        raise ValueError("Invalid source URL")
    u=urlsplit(url)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.port not in (None,443) or u.fragment:
        raise ValueError("Invalid source URL")
    return u

def load_catalog(path):
    with open(path,encoding="utf-8") as handle:
        return parse_catalog(json.load(handle))

def parse_catalog(raw):
    """Validate a decoded catalog without reading files or enabling sources."""
    if not isinstance(raw,dict) or set(raw)!={"version","sources"} or type(raw["version"]) is not int or raw["version"]!=1 or not isinstance(raw["sources"],list) or len(raw["sources"])>1000:
        raise ValueError("Invalid source catalog")
    result=[]
    seen=set()
    fields={"provider","slug","employer","region","allowed_hosts","careers_url","board_url","verified_on","enabled"}
    for row in raw["sources"]:
        if not isinstance(row,dict) or set(row)!=fields or type(row["enabled"]) is not bool or not isinstance(row["allowed_hosts"],list):
            raise ValueError("Invalid source entry")
        board=Board(row["provider"],row["slug"],row["employer"],tuple(row["allowed_hosts"]),row["region"])
        _https(row["careers_url"])
        target=_https(row["board_url"])
        if board.provider=="greenhouse":
            expected_hosts={"boards.greenhouse.io","job-boards.greenhouse.io"}
        elif board.provider=="smartrecruiters":
            expected_hosts={"jobs.smartrecruiters.com"}
        else:
            expected_hosts={"jobs.eu.lever.co"} if board.region=="eu" else {"jobs.lever.co"}
        if target.hostname not in expected_hosts or target.hostname not in board.allowed_hosts or not set(board.allowed_hosts)<=expected_hosts or target.path.strip("/")!=board.slug or target.query:
            raise ValueError("Board evidence does not match configured provider")
        day=date.fromisoformat(row["verified_on"])
        if board.source in seen:
            raise ValueError("Duplicate board")
        seen.add(board.source)
        result.append(Source(board,row["careers_url"],row["board_url"],day,row["enabled"]))
    return tuple(result)

def authorized_boards(sources, *, operator_approved, egress_qualified, today):
    """Call only from trusted service; no environment variable can alone enable collection.
    The operator must explicitly approve the exact Board configuration.
    """
    if egress_qualified is not True:
        return ()
    return tuple(s.board for s in sources if s.enabled and s.board in operator_approved and 0 <= (today-s.verified_on).days <= 30)
