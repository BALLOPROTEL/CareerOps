"""Private, read-only J03/J04 review batch. No collection, reservation or delivery.

The caller supplies offers already acquired under its source policy, and a
trusted, tenant-bound read repository. This module is not a network endpoint
or an authorization to act. A later write path must recheck rules atomically.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256

from careerops.batch import PlannedOffer, plan_batch
from careerops.cv_bundle import DraftBundle, compose_draft
from careerops.cv_message import ApplicationDraft
from careerops.cv_store import approved_document
from careerops.dashboard_snapshot import read_dashboard
from careerops.discovery import Offer
from careerops.persistence import profile_payload


@dataclass(frozen=True)
class ReviewItem:
    plan: PlannedOffer = field(repr=False)
    bundle: DraftBundle | None = field(default=None, repr=False)


@dataclass(frozen=True)
class ReviewBatch:
    items: tuple[ReviewItem, ...] = field(repr=False)

    def summary(self):
        """Only aggregate counts, suitable for an orchestration result."""
        decisions = Counter(item.plan.decision for item in self.items)
        return {
            "result": "REVIEW_ONLY",
            "offers": len(self.items),
            "drafts": sum(item.bundle is not None for item in self.items),
            "review": decisions["review"],
            "duplicate": decisions["duplicate"],
            "deferred": decisions["deferred"],
            "reservations_created": 0,
            "applications_sent": 0,
        }


def _qualification(repository):
    raw = deepcopy(repository.approved_profile())
    if not isinstance(raw, dict) or type(raw.get("version")) is not int or raw["version"] < 1:
        raise PermissionError("Approved qualification profile required")
    profile_payload(raw.get("data"))
    return raw


def _check_state(repository, initial):
    # Reject changes including day rollover, quota consumption and stop.
    # This is an observational guard, not a transaction or reservation.
    if read_dashboard(repository) != initial:
        raise PermissionError("Simulation state changed; retry after review")


def _check_bundle(bundle, qualification, document):
    if not isinstance(bundle, DraftBundle) or not isinstance(bundle.message, ApplicationDraft):
        raise ValueError("Invalid review bundle type")
    allowed = {fact.id for fact in document.facts if fact.approved}
    ids = bundle.selected_fact_ids
    message = bundle.message
    if (
        bundle.qualification_version != qualification["version"]
        or bundle.documentary_version != document.version
        or bundle.requires_review is not True
        or type(bundle.applications_sent) is not int
        or bundle.applications_sent != 0
        or not ids or len(ids) != len(set(ids)) or not set(ids) <= allowed
        or message.requires_review is not True
        or type(message.applications_sent) is not int
        or message.applications_sent != 0
        or not message.evidence_ids or not set(message.evidence_ids) <= set(ids)
        or not bundle.pdf.startswith(b"%PDF-")
        or sha256(bundle.pdf).hexdigest() != bundle.cv_sha256
        or sha256((message.subject + "\n" + message.body).encode()).hexdigest() != bundle.message_sha256
    ):
        raise ValueError("Invalid review bundle")


def prepare_review_batch(repository, offers):
    """Plan at most 500 offers; render at most the observed remaining quota.

    Non-priority, duplicate, ambiguous and deferred offers get no draft.
    Fail the entire call on an invalid artifact or changed observed state or
    approved profile. No partial result is exported, written or submitted.
    """
    if not isinstance(offers, (list, tuple)) or len(offers) > 500:
        raise ValueError("Invalid or oversized review batch")
    if any(type(offer) is not Offer for offer in offers):
        raise ValueError("Expected parsed offers")
    initial = read_dashboard(repository)
    if not initial.simulation_reservations_allowed:
        raise PermissionError("Simulation gate blocked")

    qualification = _qualification(repository)
    document = approved_document(repository)
    plan = plan_batch(repository, offers)
    if (
        plan["profile_version"] != qualification["version"]
        or plan["remaining_capacity"] != initial.remaining_simulation_quota
        or plan["planned"] > initial.remaining_simulation_quota
    ):
        raise PermissionError("Simulation plan changed; retry after review")

    items = []
    for item in plan["items"]:
        if item.decision != "planned_simulation":
            items.append(ReviewItem(item))
            continue
        _check_state(repository, initial)
        if _qualification(repository) != qualification or approved_document(repository) != document:
            raise PermissionError("Approved profile changed; retry after review")
        bundle = compose_draft(repository, item.offer)
        _check_bundle(bundle, qualification, document)
        items.append(ReviewItem(item, bundle))

    _check_state(repository, initial)
    if _qualification(repository) != qualification or approved_document(repository) != document:
        raise PermissionError("Approved profile changed; retry after review")
    return ReviewBatch(tuple(items))
