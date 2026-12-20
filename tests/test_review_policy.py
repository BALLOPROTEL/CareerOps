from contextlib import nullcontext
from datetime import timedelta
from hashlib import sha256
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
from threading import Thread
import unittest
from unittest.mock import Mock, patch

from careerops.review_http import REVIEW_PATH, make_snapshot_review_handler
from careerops.review_policy import admit_operator_snapshot
from careerops.review_service import build_https_operator_review
from test_review_batch import ReadRepository, bundle
from test_review_sources import BOARD, NOW, encode

TOKEN = "fixture_" + "p" * 40


def json_bytes(value):
    return json.dumps(value, allow_nan=False).encode("utf-8")


def catalog(**overrides):
    row = {"provider": BOARD.provider, "slug": BOARD.slug, "employer": BOARD.employer,
           "region": BOARD.region, "allowed_hosts": list(BOARD.allowed_hosts),
           "careers_url": "https://example.invalid/careers",
           "board_url": "https://boards.greenhouse.io/fictional-ci",
           "verified_on": (NOW.date() - timedelta(days=30)).isoformat(), "enabled": True}
    return json_bytes({"version": 1, "sources": [{**row, **overrides}]})


def approval(catalog_raw, snapshot_raw, **overrides):
    return json_bytes({
        "version": 1, "source": BOARD.source, "approved": True, "egress_qualified": True,
        "catalog_sha256": sha256(catalog_raw).hexdigest(),
        "snapshot_sha256": sha256(snapshot_raw).hexdigest(),
        "approved_at": NOW.strftime("%Y-%m-%dT%H:%M:%SZ"), **overrides,
    })


class ReviewPolicyTests(unittest.TestCase):
    def admit(self, c=None, s=None, a=None, *, now=NOW, **overrides):
        c = catalog() if c is None else c
        s = encode() if s is None else s
        a = approval(c, s, **overrides) if a is None else a
        return admit_operator_snapshot(c, s, a, now=now)

    def test_exact_approval_expiry_and_clock_rollback(self):
        snap = self.admit()
        self.assertEqual(len(snap.offers_at(NOW)), 1)
        self.assertEqual(len(snap.offers_at(NOW + timedelta(hours=12, seconds=-1))), 1)
        # Day 31 UTC rejects despite snapshot only 12h old.
        with self.assertRaises(PermissionError):
            snap.offers_at(NOW + timedelta(hours=12))
        late = self.admit(now=NOW + timedelta(seconds=1), approved_at="2026-12-20T12:00:01Z")
        with self.assertRaises(PermissionError):
            late.offers_at(NOW)

    def test_snapshot_ttl_remains_independent(self):
        snap = self.admit(c=catalog(verified_on=NOW.date().isoformat()))
        self.assertEqual(len(snap.offers_at(NOW + timedelta(hours=24))), 1)
        with self.assertRaises(PermissionError):
            snap.offers_at(NOW + timedelta(hours=24, seconds=1))

    def test_exact_catalog_and_snapshot_bytes(self):
        c, s = catalog(), encode()
        a = approval(c, s)
        for t, u in ((c + b" ", s), (c, s + b" "), (catalog(employer="Other"), s)):
            with self.assertRaises(PermissionError):
                self.admit(t, u, a)
        for field in ("catalog_sha256", "snapshot_sha256"):
            with self.assertRaises(ValueError):
                self.admit(**{field: "Z" * 64})

    def test_disabled_missing_unverified_and_different_source_denied(self):
        for c in (catalog(enabled=False),
                  catalog(verified_on=(NOW.date() - timedelta(days=31)).isoformat()),
                  catalog(verified_on=(NOW.date() + timedelta(days=1)).isoformat())):
            with self.assertRaises(PermissionError):
                self.admit(c=c)
        for override in ({"approved": False}, {"egress_qualified": False},
                         {"source": "greenhouse:global:other"}):
            with self.assertRaises(PermissionError):
                self.admit(**override)
        with self.assertRaises(PermissionError):
            self.admit(s=encode(source="greenhouse:global:other"))
        # A digest-bound approval cannot enable any checked-in disabled board.
        real = (Path(__file__).resolve().parents[1] / "config" / "sources.json").read_bytes()
        from careerops.registry import parse_catalog
        for source in parse_catalog(json.loads(real)):
            self.assertFalse(source.enabled)
            with self.assertRaises(PermissionError):
                self.admit(c=real, s=encode(source=source.board.source), source=source.board.source)

    def test_approval_chronology(self):
        for time in ("2026-12-20T12:00:01Z", "2026-12-20T11:59:59Z"):
            with self.assertRaises(PermissionError):
                self.admit(approved_at=time)
        for time in ("2026-12-20T12:00:00+00:00", "2026-02-31T12:00:00Z", None):
            with self.assertRaises(ValueError):
                self.admit(approved_at=time)
        with self.assertRaises(ValueError):
            self.admit(now=NOW.replace(tzinfo=None))

    def test_strict_contracts_and_limits(self):
        c, s = catalog(), encode()
        a = approval(c, s)
        for raw in (a.replace(b'"approved": true', b'"approved": true, "approved": true'),
                    approval(c, s, version=True), approval(c, s, extra=True),
                    approval(c, s, approved=1), a+b" "*4096):
            with self.assertRaises(ValueError):
                self.admit(c, s, raw)
        for raw in (c.replace(b'"enabled": true', b'"enabled": true, "enabled": true'),
                    c.replace(b'"version": 1', b'"version": true'),
                    c.replace(b'"enabled": true', b'"enabled": NaN'), c+b" "*131072):
            with self.assertRaises(ValueError):
                self.admit(c=raw)
        obj = json.loads(c)
        obj["sources"] *= 2
        with self.assertRaises(ValueError):
            self.admit(c=json_bytes(obj))

    def test_invalid_approval_never_binds_socket_or_opens_sql(self):
        c, s = catalog(), encode()
        scope = Mock()
        with patch("careerops.review_service.build_https_snapshot_review") as build:
            with self.assertRaises(PermissionError):
                build_https_operator_review(scope, c, s, approval(c, s, approved=False),
                                            TOKEN, address="127.0.0.1",
                                            cert_file="unused", key_file="unused", clock=lambda: NOW)
            build.assert_not_called()
            scope.assert_not_called()


class ReviewPolicyHTTPTests(unittest.TestCase):
    def test_policy_expiry_before_sql_and_during_render(self):
        c, s = catalog(), encode()
        snap = admit_operator_snapshot(c, s, approval(c, s), now=NOW)
        clock = Mock(return_value=NOW)
        repo = ReadRepository()
        scope = Mock(side_effect=lambda: nullcontext(repo))
        handler = make_snapshot_review_handler(scope, snap, TOKEN, clock=clock)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def request():
                    conn = HTTPConnection("127.0.0.1", server.server_port, timeout=4)
                    try:
                        conn.request("POST", REVIEW_PATH, headers={"Authorization": "Bearer " + TOKEN})
                        response = conn.getresponse()
                        return response.status, json.loads(response.read())
                    finally:
                        conn.close()

                deadline = NOW + timedelta(hours=12)
                clock.return_value = deadline
                self.assertEqual(request(), (409, {"error": "review_blocked"}))
                scope.assert_not_called()
                clock.return_value = NOW

                def render(*_):
                    clock.return_value = deadline
                    return bundle()

                with patch("careerops.review_batch.compose_draft", side_effect=render) as renderer:
                    self.assertEqual(request(), (409, {"error": "review_blocked"}))
                    renderer.assert_called_once()
                scope.assert_called_once()
                self.assertEqual(request(), (409, {"error": "review_blocked"}))
                scope.assert_called_once()
            finally:
                server.shutdown()
                thread.join(5)
