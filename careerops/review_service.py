"""Private HTTPS composition listener library; no process or deployment entrypoint.

The trusted caller supplies the SQL scope and already approved, parsed source
offers. HTTP accepts only the bodyless review request and returns counts.
A separate TLS identity and credential, isolated networks, qualified source
policy and operator review are deployment prerequisites.
"""
from datetime import datetime, timezone

from careerops.n8n_status_bridge import build_private_https_server
from careerops.review_http import make_review_handler, make_snapshot_review_handler
from careerops.review_policy import admit_operator_snapshot

REVIEW_HOST = "careerops-review.internal"


def _utc_now():
    return datetime.now(timezone.utc)


def build_https_review(repository_scope, offers, token, *, address, cert_file, key_file, port=0):
    """Bounded TLS workers and single generation slot; no status or write route."""
    return build_private_https_server(
        make_review_handler(repository_scope, offers, token), address=address,
        cert_file=cert_file, key_file=key_file, port=port)


def build_https_snapshot_review(repository_scope, snapshot, token, *, address, cert_file, key_file,
                                port=0, clock=None):
    """Private snapshot listener; no refresh, acquisition, persistence or deployment."""
    return build_private_https_server(
        make_snapshot_review_handler(repository_scope, snapshot, token,
                                     clock=_utc_now if clock is None else clock),
        address=address, cert_file=cert_file, key_file=key_file, port=port)


def build_https_operator_review(repository_scope, catalog_raw, snapshot_raw, approval_raw, token, *,
                                address, cert_file, key_file, port=0, clock=None):
    """Admit trusted operator credentials before creating a listening socket.

    The caller must enforce separate credential provenance, read-only mounts,
    and network isolation. No file collection, refresh, entrypoint or writes.
    """
    trusted_clock = _utc_now if clock is None else clock
    snapshot = admit_operator_snapshot(catalog_raw, snapshot_raw, approval_raw, now=trusted_clock())
    return build_https_snapshot_review(repository_scope, snapshot, token, address=address,
                                       cert_file=cert_file, key_file=key_file, port=port,
                                       clock=trusted_clock)
