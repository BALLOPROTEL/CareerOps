"""Private, read-only request to prepare a trusted batch; no server entry point.

The caller supplies a tenant-bound repository scope and an already parsed,
operator-authorized batch. A dedicated credential and a verified private TLS
listener are mandatory deployment prerequisites. No client-controlled offer,
tenant, path, source, credential, mode or template enters the engine.
"""
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
import json
import re
from threading import Lock

from careerops.discovery import Offer
from careerops.review_batch import prepare_review_batch
from careerops.review_sources import ReviewSnapshot

REVIEW_PATH = "/v1/review-batch"
_HEADER_NAME = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
_HEADER_VALUE = re.compile(r"[\t\x20-\x7e]*")
_REQUEST_LINES = tuple(
    f"POST {REVIEW_PATH} HTTP/{version}\r\n".encode("ascii")
    for version in ("1.0", "1.1")
)


def _validated_summary(report):
    result = report.summary()
    fields = ("offers", "drafts", "review", "duplicate", "deferred",
              "reservations_created", "applications_sent")
    if (
        not isinstance(result, dict)
        or set(result) != {"result", *fields}
        or result["result"] != "REVIEW_ONLY"
        or any(type(result[name]) is not int or not 0 <= result[name] <= 500 for name in fields)
        or result["drafts"] > 10
        or result["offers"] != sum(result[name] for name in fields[1:5])
        or result["reservations_created"] != 0
        or result["applications_sent"] != 0
    ):
        raise ValueError("Invalid aggregate review result")
    # Construct only the allowed response. Never serialize the private report.
    return {"result": "REVIEW_ONLY", **{name: result[name] for name in fields}}


def make_review_handler(repository_scope, offers, token):
    """Bodyless POST; recompute the simulation gate and return aggregate counts.

    Only one generation may run at a time per handler factory. This is not a
    rate limit, persistent job queue, reservation, or deployable listener.
    The trusted caller still needs bounded TLS workers and egress controls.
    """
    return _make_review_handler(repository_scope, offers, token, lambda: None)


def make_snapshot_review_handler(repository_scope, snapshot, token, *, clock):
    """Trusted, digest-qualified snapshot; reject expiry before SQL and response."""
    if type(snapshot) is not ReviewSnapshot or not callable(clock):
        raise ValueError("Trusted review snapshot and clock required")

    def check_freshness():
        return snapshot.offers_at(clock())

    return _make_review_handler(repository_scope, check_freshness(), token, check_freshness)


def _make_review_handler(repository_scope, offers, token, check_freshness):
    if (
        not isinstance(token, str) or not 32 <= len(token) <= 128
        or not token.isascii() or not all(c.isalnum() or c in "-_" for c in token)
    ):
        raise ValueError("Invalid review token")
    if not isinstance(offers, (list, tuple)) or len(offers) > 500:
        raise ValueError("Invalid trusted offer batch")
    fixed_offers = tuple(offers)
    if any(type(offer) is not Offer for offer in fixed_offers):
        raise ValueError("Expected parsed offers")
    expected = ("Bearer " + token).encode("ascii")
    generation = Lock()

    class ReviewHandler(BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, *_):
            pass

        def _json(self, code, payload):
            data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.close_connection = True
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def send_error(self, code, message=None, explain=None):
            # Also suppress echoed methods/parser errors in the base handler.
            self._json(code, {"error": "invalid_request"})

        def do_POST(self):
            # BaseHTTPRequestHandler normalizes a leading double slash. Require
            # the original wire target (and request-line framing), not just path.
            if self.raw_requestline not in _REQUEST_LINES or self.path != REVIEW_PATH:
                self._json(404, {"error": "not_found"})
                return
            # HTTPMessage is based on the permissive email parser: malformed
            # fields can hide later framing/auth headers in its payload. Reject
            # defects, payloads, obsolete folding and invalid octets before auth
            # and before opening the repository.
            if (self.headers.defects or self.headers.get_payload()
                    or any(not _HEADER_NAME.fullmatch(name)
                           or not _HEADER_VALUE.fullmatch(value)
                           for name, value in self.headers.raw_items())):
                self._json(400, {"error": "invalid_request"})
                return
            auth = self.headers.get_all("Authorization", [])
            if len(auth) != 1 or not compare_digest(auth[0].encode("utf-8"), expected):
                self._json(401, {"error": "unauthorized"})
                return
            if (self.headers.get_all("Transfer-Encoding")
                    or self.headers.get_all("Expect")
                    or self.headers.get_all("Content-Length", []) not in ([], ["0"])):
                self._json(400, {"error": "invalid_request"})
                return
            if not generation.acquire(blocking=False):
                self._json(429, {"error": "review_busy"})
                return
            try:
                check_freshness()
                with repository_scope() as repository:
                    payload = _validated_summary(prepare_review_batch(repository, fixed_offers))
                check_freshness()
                if payload["offers"] != len(fixed_offers):
                    raise ValueError("Unexpected review batch size")
                code = 200
            except PermissionError:
                code, payload = 409, {"error": "review_blocked"}
            except Exception:
                code, payload = 503, {"error": "review_unavailable"}
            finally:
                generation.release()
            self._json(code, payload)

        def _unsupported(self):
            self._json(405, {"error": "method_not_allowed"})

        do_GET = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _unsupported

    return ReviewHandler
