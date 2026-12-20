from datetime import datetime, timedelta, timezone
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import unittest

from careerops.discovery import Board
from careerops.registry import authorized_boards, load_catalog
from careerops.review_sources import load_review_snapshot, MAX_SNAPSHOT_BYTES, MAX_SNAPSHOT_OFFERS

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
BOARD = Board("greenhouse", "fictional-ci", "Fictional employer", ("boards.greenhouse.io",))
ROW = {"id": 123, "title": "Junior DevOps", "absolute_url": "https://boards.greenhouse.io/fictional-ci/jobs/123",
       "content": "<p>Linux Docker</p>", "location": {"name": "Paris"}}


def encode(**overrides):
    data = {"version": 1, "source": BOARD.source, "observed_at": "2026-12-20T12:00:00Z",
            "payload": {"jobs": [ROW]}}
    return json.dumps({**data, **overrides}, allow_nan=False).encode("utf-8")


class ReviewSnapshotTests(unittest.TestCase):
    def load(self, raw, *, expected=None, boards=(BOARD,), now=NOW):
        return load_review_snapshot(raw, expected_sha256=expected or sha256(raw).hexdigest(),
                                    approved_boards=boards, now=now)

    def test_exact_snapshot_and_freshness_on_reuse(self):
        snapshot = self.load(encode())
        offers = snapshot.offers_at(NOW)
        self.assertIsInstance(offers, tuple)
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].source, BOARD.source)
        self.assertEqual(offers[0].employer, BOARD.employer)
        self.assertEqual(offers[0].description, "Linux Docker")
        self.assertNotIn("Junior DevOps", repr(snapshot))
        self.assertEqual(snapshot.offers_at(NOW + timedelta(hours=24)), offers)
        for when in (NOW - timedelta(seconds=1), NOW + timedelta(hours=24, seconds=1)):
            with self.assertRaises(PermissionError):
                snapshot.offers_at(when)

    def test_digest_required_and_exact(self):
        raw = encode()
        for digest in ("", "A"*64, "z"*64):
            with self.assertRaises(ValueError):
                load_review_snapshot(raw, expected_sha256=digest, approved_boards=(BOARD,), now=NOW)
        with self.assertRaises(PermissionError):
            self.load(raw, expected=sha256(raw + b" ").hexdigest())
        with self.assertRaises(PermissionError):
            self.load(raw + b" ", expected=sha256(raw).hexdigest())

    def test_disabled_or_unapproved_boards_remain_denied(self):
        catalog = load_catalog(Path(__file__).resolve().parents[1] / "config" / "sources.json")
        approved = authorized_boards(catalog, operator_approved=tuple(s.board for s in catalog),
                                     egress_qualified=True, today=NOW.date())
        self.assertEqual(approved, ())
        with self.assertRaises(PermissionError):
            self.load(encode(source=catalog[0].board.source), boards=approved)
        with self.assertRaises(PermissionError):
            self.load(encode(), boards=(replace(BOARD, slug="other"),))
        with self.assertRaises(ValueError):
            self.load(encode(), boards=(BOARD, replace(BOARD, employer="Ambiguous")))

    def test_future_stale_and_naive_time_rejected(self):
        for timestamp in ("2026-12-19T11:59:59Z", "2026-12-20T12:00:01Z"):
            with self.assertRaises(PermissionError):
                self.load(encode(observed_at=timestamp))
        for timestamp in ("2026-12-20T12:00:00+00:00", "2026-12-20", "2026-02-31T12:00:00Z"):
            with self.assertRaises(ValueError):
                self.load(encode(observed_at=timestamp))
        with self.assertRaises(ValueError):
            self.load(encode(), now=NOW.replace(tzinfo=None))

    def test_strict_envelope_and_bounded_json(self):
        raw = encode()
        cases = (b"", b"x"*(MAX_SNAPSHOT_BYTES+1), b"\xff", encode(version=True),
                 encode(extra="ignored"), raw.replace(b'"version": 1', b'"version": 1, "version": 1'),
                 raw.replace(b'"id": 123', b'"id": 123, "id": 123'),
                 raw.replace(b'"id": 123', b'"id": NaN'))
        for data in cases:
            with self.subTest(length=len(data)), self.assertRaises(ValueError):
                self.load(data)

    def test_invalid_feed_rejected_without_partial_acceptance(self):
        for payload in ({"jobs": [ROW, ROW]}, {"jobs": [ROW, {**ROW, "id": 124,
                        "absolute_url": "https://unapproved.invalid/job"}]},
                        {"jobs": [ROW] * (MAX_SNAPSHOT_OFFERS+1)}, [], {}):
            with self.assertRaises(ValueError):
                self.load(encode(payload=payload))
        self.assertEqual(self.load(encode(payload={"jobs": []})).offers_at(NOW), ())

    def test_lever_snapshot_uses_exact_approved_board(self):
        board = Board("lever", "fictional-ci", "Fictional employer", ("jobs.lever.co",))
        payload = [{"id": "l1", "text": "DevOps", "hostedUrl": "https://jobs.lever.co/fictional-ci/l1",
                    "descriptionPlain": "Linux", "categories": {"location": "Paris"}}]
        snapshot = self.load(encode(source=board.source, payload=payload), boards=(board,))
        self.assertEqual(snapshot.offers_at(NOW)[0].source, board.source)
