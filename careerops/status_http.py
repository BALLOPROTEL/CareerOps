"""Private read-only status HTTP contract; no deployment or sender entry point."""
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
import json

from careerops.dashboard_snapshot import read_dashboard


def make_status_handler(repository_scope, token):
    """Build a handler around a trusted, fixed-tenant repository context manager.

    The caller owns binding, transport security, connection lifetime and the
    token. No endpoint can choose a tenant, alter a control, or reserve quota.
    A status observation is not permission to perform an action.
    """
    if not isinstance(token, str) or not 32 <= len(token) <= 128 or not token.isascii() or not all(c.isalnum() or c in "-_" for c in token):
        raise ValueError("Invalid status service token")
    expected = ("Bearer " + token).encode("ascii")

    class StatusHandler(BaseHTTPRequestHandler):
        timeout = 15

        def log_message(self, *_):
            # No request paths, headers, tokens or backend details in logs.
            pass

        def _json(self, code, payload):
            data = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
            self.close_connection = True

        def do_GET(self):
            if self.path != "/v1/simulation-status":
                self._json(404, {"error": "not_found"})
                return
            auth = self.headers.get_all("Authorization", [])
            if len(auth) != 1 or not compare_digest(auth[0].encode("utf-8"), expected):
                self._json(401, {"error": "unauthorized"})
                return
            if self.headers.get_all("Transfer-Encoding") or self.headers.get_all("Content-Length", []) not in ([], ["0"]):
                self._json(400, {"error": "invalid_request"})
                return
            try:
                with repository_scope() as repository:
                    snapshot = read_dashboard(repository)
                payload = {
                    "mode": snapshot.mode,
                    "quota_day": snapshot.quota_day,
                    "emergency_stop": snapshot.emergency_stop,
                    "daily_limit": snapshot.daily_limit,
                    "simulated_today": snapshot.reservations_simulated_today,
                    "applications_sent": snapshot.applications_sent_by_careerops,
                }
            except Exception:
                # A DB outage, malformed state, or invalid live counter must
                # never be interpreted as a permissive state or leak details.
                self._json(503, {"error": "status_unavailable"})
                return
            self._json(200, payload)

        def _unsupported(self):
            self._json(405, {"error": "method_not_allowed"})

        do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = _unsupported

    return StatusHandler
