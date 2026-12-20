"""Offline admission of an operator-approved, bounded feed snapshot.

No file, network, SQL or delivery operation. The trusted caller supplies the
exact approved boards from the source-policy decision, expected SHA-256 from
separate operator configuration, and an aware clock. Hash matching verifies
bytes, not provenance or permission to collect a feed.
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import json
import re

from careerops.discovery import Board, Offer, parse_feed

MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
MAX_SNAPSHOT_OFFERS = 500
MAX_AGE = timedelta(hours=24)


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate snapshot field")
        result[key] = value
    return result


def _invalid_constant(_):
    raise ValueError("Invalid snapshot JSON constant")


def decode_review_json(raw, *, limit):
    """Parse bounded, strict UTF-8 JSON, including nested duplicate detection."""
    if type(raw) is not bytes or not 0 < len(raw) <= limit:
        raise ValueError("Invalid review JSON size or type")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                          parse_constant=_invalid_constant)
    except (ValueError, TypeError, RecursionError):
        raise ValueError("Invalid review JSON") from None


def _check_freshness(observed_at, now):
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Aware review clock required")
    if not timedelta(0) <= now.astimezone(timezone.utc) - observed_at <= MAX_AGE:
        raise PermissionError("Review snapshot expired or not yet valid")


@dataclass(frozen=True)
class ReviewSnapshot:
    source: str
    observed_at: datetime
    _offers: tuple[Offer, ...] = field(repr=False)
    _approval_window: tuple[datetime, datetime] | None = field(default=None, repr=False)

    def offers_at(self, now):
        """Recheck freshness before each use, not just at admission."""
        _check_freshness(self.observed_at, now)
        if self._approval_window is not None:
            approved_at, valid_until = self._approval_window
            if not approved_at <= now.astimezone(timezone.utc) < valid_until:
                raise PermissionError("Review source approval expired or not yet valid")
        return self._offers


def load_review_snapshot(raw, *, expected_sha256, approved_boards, now):
    """Admit one complete feed, never silently truncate or partly accept it.

    approved_boards must be the trusted result of the operator's source policy
    (including enabled, exact Board approval, current verification, egress
    qualification), not information declared inside the snapshot itself.
    No source is enabled by invoking this function.
    """
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_SNAPSHOT_BYTES:
        raise ValueError("Invalid snapshot size or type")
    if (type(expected_sha256) is not str
            or re.fullmatch(r"[a-f0-9]{64}", expected_sha256) is None):
        raise ValueError("Expected snapshot digest required")
    if not compare_digest(sha256(raw).hexdigest(), expected_sha256):
        raise PermissionError("Review snapshot integrity mismatch")
    if (not isinstance(approved_boards, (tuple, list))
            or any(type(board) is not Board for board in approved_boards)):
        raise ValueError("Expected exact approved boards")
    boards = {board.source: board for board in approved_boards}
    if len(boards) != len(approved_boards):
        raise ValueError("Ambiguous approved boards")
    try:
        data = decode_review_json(raw, limit=MAX_SNAPSHOT_BYTES)
        if (type(data) is not dict
                or set(data) != {"version", "source", "observed_at", "payload"}
                or type(data["version"]) is not int or data["version"] != 1
                or type(data["source"]) is not str
                or type(data["observed_at"]) is not str
                or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",
                                data["observed_at"]) is None):
            raise ValueError("Invalid snapshot envelope")
        observed_at = datetime.fromisoformat(data["observed_at"])
    except (ValueError, TypeError, RecursionError):
        raise ValueError("Invalid review snapshot envelope") from None
    if data["source"] not in boards:
        raise PermissionError("Snapshot source not approved")
    _check_freshness(observed_at, now)
    board = boards[data["source"]]
    payload = data["payload"]
    rows = payload
    if board.provider == "greenhouse":
        rows = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or len(rows) > MAX_SNAPSHOT_OFFERS:
        raise ValueError("Invalid or oversized snapshot feed")
    try:
        offers = tuple(parse_feed(board, payload))
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("Invalid review snapshot feed") from None
    return ReviewSnapshot(board.source, observed_at, offers)
