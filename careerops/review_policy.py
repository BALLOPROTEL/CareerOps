"""Private offline operator admission; no acquisition or self-approval.

The approval bytes must come from a separately authorized operator-controlled
credential, not from the source, HTTP request or mutable environment. Digest
matching binds exact inputs; it is not a signature, proof of access rights,
or independent proof of egress qualification.
"""
from dataclasses import replace
from datetime import datetime, time, timedelta, timezone
from hashlib import sha256
from hmac import compare_digest
import re

from careerops.registry import authorized_boards, parse_catalog
from careerops.review_sources import decode_review_json, load_review_snapshot

MAX_CATALOG_BYTES = 128 * 1024
MAX_APPROVAL_BYTES = 4096
_APPROVAL_FIELDS = {"version", "source", "catalog_sha256", "snapshot_sha256",
                    "approved_at", "approved", "egress_qualified"}


def _verify_digest(raw, expected):
    if type(expected) is not str or re.fullmatch(r"[a-f0-9]{64}", expected) is None:
        raise ValueError("Exact source approval digest required")
    if type(raw) is not bytes or not compare_digest(sha256(raw).hexdigest(), expected):
        raise PermissionError("Source approval integrity mismatch")


def _approval_time(value):
    if (type(value) is not str
            or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value) is None):
        raise ValueError("UTC source approval timestamp required")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise ValueError("Invalid source approval timestamp") from None


def admit_operator_snapshot(catalog_raw, snapshot_raw, approval_raw, *, now):
    """Match one independently approved board and exact snapshot, fail closed.

    The operator credential asserts explicit approval and an egress qualification
    decision. The caller must enforce trusted provenance and isolate the process.
    No refresh or policy revocation polling; replace via controlled stop/restart.
    """
    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("Aware review clock required")
    now = now.astimezone(timezone.utc)
    approval = decode_review_json(approval_raw, limit=MAX_APPROVAL_BYTES)
    if (type(approval) is not dict or set(approval) != _APPROVAL_FIELDS
            or type(approval["version"]) is not int or approval["version"] != 1
            or type(approval["source"]) is not str or not approval["source"]
            or type(approval["approved"]) is not bool
            or type(approval["egress_qualified"]) is not bool):
        raise ValueError("Invalid source approval contract")
    if not approval["approved"] or not approval["egress_qualified"]:
        raise PermissionError("Source approval or egress qualification absent")
    approved_at = _approval_time(approval["approved_at"])
    if approved_at > now:
        raise PermissionError("Source approval not yet valid")

    catalog = decode_review_json(catalog_raw, limit=MAX_CATALOG_BYTES)
    _verify_digest(catalog_raw, approval["catalog_sha256"])
    try:
        sources = parse_catalog(catalog)
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise ValueError("Invalid private source catalog") from None
    selected = tuple(source for source in sources if source.board.source == approval["source"])
    if len(selected) != 1:
        raise PermissionError("Source not uniquely approved")
    source = selected[0]
    boards = authorized_boards(sources, operator_approved=(source.board,),
                              egress_qualified=approval["egress_qualified"], today=now.date())
    if boards != (source.board,) or approved_at.date() < source.verified_on:
        raise PermissionError("Source disabled, unverified or expired")
    snapshot = load_review_snapshot(snapshot_raw, expected_sha256=approval["snapshot_sha256"],
                                    approved_boards=boards, now=now)
    if snapshot.observed_at > approved_at:
        raise PermissionError("Snapshot observed after approval")
    # The existing policy permits verification age 0..30 UTC calendar days.
    # It expires at the first instant of day 31, even if the snapshot is fresh.
    try:
        valid_until = datetime.combine(source.verified_on + timedelta(days=31), time.min,
                                       tzinfo=timezone.utc)
    except OverflowError:
        raise ValueError("Invalid source verification date") from None
    result = replace(snapshot, _approval_window=(approved_at, valid_until))
    result.offers_at(now)
    return result
