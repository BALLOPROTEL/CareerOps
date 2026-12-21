"""Private operator-side publication candidate; no HTTP, SQL writes or sending.

The operator supplies an already opened trusted directory descriptor and a
trusted tenant/recipient binding. The caller must enforce location, retention
and key policy; this module cannot authenticate the operator or the recipient.
"""
from dataclasses import dataclass
import os
import secrets
import stat
from uuid import UUID

from careerops.cv_store import approved_document
from careerops.dashboard_snapshot import read_dashboard
from careerops.review_batch import _qualification
from scripts.review_archive import _check_context, encrypt_review_archive


@dataclass(frozen=True)
class ArchiveDestination:
    """Trusted configuration, never constructed from an offer or HTTP body."""
    tenant_id: str
    recipient: str


class ArchivePublicationUncertain(RuntimeError):
    """Final publication or pending-file cleanup could not be confirmed.

    Do not automatically retry; inspect the two opaque names privately.
    """
    def __init__(self, archive_name, pending_name):
        self.archive_name = archive_name
        self.pending_name = pending_name
        super().__init__("Archive publication requires operator reconciliation")


def _private_directory(fd):
    info = os.fstat(fd)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise PermissionError("An owner-only archive directory is required")


def _publish(fd, ciphertext, check_context):
    token = secrets.token_hex(16)
    temporary = ".pending-" + token
    archive = "review-" + token + ".age"
    created = False
    published = False
    try:
        # Never follow/replace an existing entry and never expose plaintext.
        file_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                          | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=fd)
        created = True
        with os.fdopen(file_fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(ciphertext)
            stream.flush()
            os.fsync(stream.fileno())
        _private_directory(fd)
        check_context()
        # The link is the atomic non-overwriting publication point.
        os.link(temporary, archive, src_dir_fd=fd, dst_dir_fd=fd,
                follow_symlinks=False)
        published = True
        os.unlink(temporary, dir_fd=fd)
        created = False
        os.fsync(fd)
        return archive
    except OSError:
        if published:
            raise ArchivePublicationUncertain(archive, temporary) from None
        raise
    finally:
        if created:
            try:
                os.unlink(temporary, dir_fd=fd)
                os.fsync(fd)
            except OSError:
                # A pending ciphertext might remain. Never remove a final
                # archive or suggest that a blind retry is safe.
                raise ArchivePublicationUncertain(archive, temporary) from None


def publish_review_archive(repository, offers, *, destination, directory_fd):
    """Encrypt a fresh review lot and publish only ciphertext in a private dir.

    The caller owns the original descriptor. Returned name is opaque and
    relative to that descriptor. No transactional database authorization:
    stop, quota, tenant and profiles are rechecked immediately before link,
    but a concurrent state transition cannot be locked by this reader.
    """
    if type(destination) is not ArchiveDestination:
        raise ValueError("Trusted archive destination required")
    tenant = str(UUID(str(repository.tenant_id)))
    if str(UUID(destination.tenant_id)) != tenant:
        raise PermissionError("Archive tenant mismatch")
    if type(directory_fd) is not int or directory_fd < 0:
        raise ValueError("Trusted directory descriptor required")
    fd = os.dup(directory_fd)
    try:
        _private_directory(fd)
        # Reject unsupported directory fsync before rendering/encryption.
        os.fsync(fd)
        initial = read_dashboard(repository)
        if not initial.simulation_reservations_allowed:
            raise PermissionError("Simulation gate blocked")
        qualification = _qualification(repository)
        document = approved_document(repository)
        ciphertext = encrypt_review_archive(repository, offers,
                                            recipient=destination.recipient)

        def check_context():
            _check_context(repository, tenant, initial, qualification, document)

        check_context()
        return _publish(fd, ciphertext, check_context)
    finally:
        os.close(fd)
