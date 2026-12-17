"""Explicitly authorized public feed acquisition. No applicant credentials or POST.

Disabled unless the exact Board is registered by a trusted operator.
Deployment must additionally enforce DNS/egress controls; this is not an SSRF sandbox.
"""
import json
import ssl
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPSHandler, HTTPRedirectHandler, ProxyHandler, Request

from careerops.discovery import parse_feed, rank

MAX_BYTES=2*1024*1024

class FeedUnavailable(RuntimeError):
    """Sanitized failure; do not retry automatically or treat as an empty feed."""

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def _open(request,timeout):
    # Disable environment proxies. Fixed official provider host, TLS validation, no redirect.
    opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ssl.create_default_context()),_NoRedirect())
    return opener.open(request,timeout=timeout)

def fetch(board, *, approved_boards, transport=None):
    if board not in approved_boards:
        raise PermissionError("Board has not been explicitly approved")
    request=Request(board.feed_url,headers={"Accept":"application/json","User-Agent":"CareerOps/0.1 (public job-feed reader)","Accept-Encoding":"identity"},method="GET")
    open_feed=transport or _open
    try:
        with open_feed(request,timeout=10) as response:
            if response.status!=200 or response.geturl()!=board.feed_url:
                raise FeedUnavailable("Unexpected response status or URL")
            if response.headers.get_content_type()!="application/json":
                raise FeedUnavailable("Unexpected content type")
            encoding=response.headers.get("Content-Encoding","identity").lower()
            if encoding!="identity":
                raise FeedUnavailable("Compressed response not accepted")
            declared=response.headers.get("Content-Length")
            if declared is not None and (not declared.isdecimal() or int(declared)>MAX_BYTES):
                raise FeedUnavailable("Feed too large or invalid length")
            raw=response.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES:
                raise FeedUnavailable("Feed too large")
    except HTTPError as exc:
        # Never echo response body, headers or URLs containing untrusted content.
        raise FeedUnavailable(f"Feed HTTP {exc.code}; review before retry") from None
    except (URLError,TimeoutError,OSError) as exc:
        raise FeedUnavailable("Feed transport failed; review before retry") from None
    try:
        payload=json.loads(raw)
        return parse_feed(board,payload)
    except (ValueError,TypeError,UnicodeError,RecursionError) as exc:
        raise FeedUnavailable("Feed schema invalid; review before retry") from None

def qualified_feed(board, profile, *, approved_boards, transport=None):
    return rank(fetch(board,approved_boards=approved_boards,transport=transport),profile)
