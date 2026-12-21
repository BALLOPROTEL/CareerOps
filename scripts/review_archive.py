"""Operator-side review archive candidate, not an HTTP/n8n or database write path.

Only a trusted tenant repository and already acquired offers are accepted.
Return encrypted bytes, never persist plaintext or choose a destination.
The observed simulation gate is not an atomic storage authorization.
"""
import base64
import json
import re
import subprocess
from uuid import UUID

from careerops.cv_store import approved_document
from careerops.dashboard_snapshot import read_dashboard
from careerops.review_batch import prepare_review_batch, _qualification


MAX_PDF_BYTES = 2 * 1024 * 1024
MAX_MESSAGE_BYTES = 32 * 1024
MAX_ARCHIVE_BYTES = 30 * 1024 * 1024
_AGE_RECIPIENT = re.compile(r"age1[023456789acdefghjklmnpqrstuvwxyz]{58}")


def _draft_record(item):
    bundle = item.bundle
    offer = item.plan.offer
    message = bundle.message
    if (
        item.plan.decision != "planned_simulation"
        or not 0 < len(bundle.pdf) <= MAX_PDF_BYTES
        or len((message.subject + "\n" + message.body).encode()) > MAX_MESSAGE_BYTES
    ):
        raise ValueError("Invalid archive draft or size")
    return {
        "offer": {"source": offer.source, "external_id": offer.external_id,
                  "title": offer.title, "employer": offer.employer,
                  "reference": offer.reference},
        "qualification_version": bundle.qualification_version,
        "documentary_version": bundle.documentary_version,
        "selected_fact_ids": bundle.selected_fact_ids,
        "evidence_ids": message.evidence_ids,
        "pdf_base64": base64.b64encode(bundle.pdf).decode("ascii"),
        "cv_sha256": bundle.cv_sha256,
        "subject": message.subject,
        "body": message.body,
        "message_sha256": bundle.message_sha256,
    }


def _check_context(repository, tenant, initial, qualification, document):
    if (str(UUID(str(repository.tenant_id))) != tenant
            or read_dashboard(repository) != initial
            or _qualification(repository) != qualification
            or approved_document(repository) != document):
        raise PermissionError("Review archive state changed")


def _encrypt(payload, recipient):
    try:
        result = subprocess.run(
            ["/usr/bin/age", "--encrypt", "--recipient", recipient],
            input=payload, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=30, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Review archive encryption failed") from None
    if (
        result.returncode != 0
        or not result.stdout.startswith(b"age-encryption.org/v1\n")
        or len(result.stdout) > MAX_ARCHIVE_BYTES + 65536
    ):
        raise RuntimeError("Review archive encryption failed")
    return result.stdout


def encrypt_review_archive(repository, offers, *, recipient):
    """Prepare a fresh review batch and encrypt its drafts with age X25519.

    A caller must bind the trusted repository and recipient independently.
    No plaintext archive is returned or written; no storage/submit permission
    is granted. Do not log returned bytes or use this as a live endpoint.
    """
    if not isinstance(recipient, str) or not _AGE_RECIPIENT.fullmatch(recipient):
        raise ValueError("An explicit age X25519 recipient is required")
    tenant = str(UUID(str(repository.tenant_id)))
    initial = read_dashboard(repository)
    if not initial.simulation_reservations_allowed:
        raise PermissionError("Simulation gate blocked")
    qualification = _qualification(repository)
    document = approved_document(repository)
    batch = prepare_review_batch(repository, offers)
    items = [item for item in batch.items if item.bundle is not None]
    if not 1 <= len(items) <= 10:
        raise ValueError("Archive requires one to ten review drafts")
    identities = [item.plan.offer.canonical_key(tenant) for item in items]
    if len(set(identities)) != len(identities):
        raise ValueError("Duplicate archive offer")
    payload = json.dumps({
        "schema": "careerops.review-archive/v1",
        "tenant_id": tenant,
        "requires_review": True,
        "reservations_created": 0,
        "applications_sent": 0,
        "drafts": [_draft_record(item) for item in items],
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ValueError("Review archive too large")
    _check_context(repository, tenant, initial, qualification, document)
    encrypted = _encrypt(payload, recipient)
    _check_context(repository, tenant, initial, qualification, document)
    return encrypted
