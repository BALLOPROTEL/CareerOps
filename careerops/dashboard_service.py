"""Private operator service. Fixed loopback bind; verified PostgreSQL TLS.

Provisioning TLS, role LOGIN, credentials and process supervision are separate
operator operations. This service cannot create roles, modify controls or send.
"""
import argparse
from http.server import ThreadingHTTPServer
from ipaddress import ip_address
import os
from pathlib import Path
import stat
import struct
from threading import BoundedSemaphore

from careerops.dashboard_web import make_dashboard_handler
from careerops.status_repository import make_read_only_scope, STATUS_ROLE

DB_HOST = "careerops-postgres.internal"
PORT = 8765
MAX_HTTP_WORKERS = 4
# Fixed systemd credential directory. No CLI/env-controlled file path.
CREDENTIAL_DIRECTORY = Path("/run/credentials/careerops-dashboard.service")
DB_SECRET_NAME = "postgres-password"
DASHBOARD_SECRET_NAME = "operator-password"
CA_NAME = "postgres-ca.pem"


def private_ipv4(addr):
    """Only RFC 1918 ranges, not arbitrary is_private addresses."""
    if addr.version != 4:
        return False
    first, second, *_ = addr.packed
    return first == 10 or (first == 172 and 16 <= second <= 31) or (first == 192 and second == 168)


def _service_only_access(fd, info, *, directory=False):
    """Check traditional private modes or the exact systemd Linux ACL.

    Since systemd 254, the apparent group bits can represent an ACL mask,
    not access for the owning group. Accept that exception only for a
    root-owned, read-only credential mount with an ACL granting this UID
    alone access. Unknown or additional ACL entries fail closed.
    """
    mode = stat.S_IMODE(info.st_mode)
    uid = os.geteuid()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or info.st_uid not in (0, uid):
        return False
    if mode & 0o7007 or mode & 0o020:
        return False
    if not directory and mode & 0o111:
        return False
    mask = (mode >> 3) & 7
    if not mask:
        return True
    allowed = (1, 5) if directory else (4,)
    if uid == 0 or info.st_uid != 0 or mask not in allowed:
        return False
    try:
        # Linux POSIX ACL xattr v2: header and canonical entries. An exact
        # match excludes all named groups, other users and owning-group access.
        undefined = 0xFFFFFFFF
        expected = struct.pack("<I", 2) + b"".join(
            struct.pack("<HHI", tag, perm, identity)
            for tag, perm, identity in (
                (0x01, (mode >> 6) & 7, undefined),  # owner
                (0x02, mask, uid),                  # named service UID only
                (0x04, 0, undefined),             # owning group
                (0x10, mask, undefined),          # mask
                (0x20, 0, undefined),             # other
            )
        )
        return bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY) and (
            os.getxattr(fd, "system.posix_acl_access") == expected
        )
    except OSError:
        return False


def credential_directory_fd():
    fd = os.open(CREDENTIAL_DIRECTORY, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if not _service_only_access(fd, os.fstat(fd), directory=True):
            raise ValueError("Trusted private credential directory required")
    except BaseException:
        os.close(fd)
        raise
    return fd


def read_secret(name):
    """Read only one of the two known credentials using a directory descriptor."""
    if name not in (DB_SECRET_NAME, DASHBOARD_SECRET_NAME):
        raise ValueError("Unknown credential name")
    directory = credential_directory_fd()
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not _service_only_access(stream.fileno(), info):
                raise ValueError("Private credential file required")
            raw = stream.read(130)
    finally:
        os.close(directory)
    value = raw.decode("ascii").removesuffix("\n")
    if not 32 <= len(value) <= 128 or not all(c.isalnum() or c in "-_" for c in value):
        raise ValueError("Invalid service credential")
    return value


def trusted_ca_path():
    directory = credential_directory_fd()
    try:
        try:
            fd = os.open(CA_NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except OSError as exc:
            raise ValueError("Trusted CA credential required") from exc
        try:
            if not _service_only_access(fd, os.fstat(fd)):
                raise ValueError("Trusted CA credential required")
        finally:
            os.close(fd)
    finally:
        os.close(directory)
    # Managed credential mount is read-only for the service; libpq opens CA.
    return CREDENTIAL_DIRECTORY / CA_NAME


def connection_factory(address, ca_file, password, *, connector=None):
    """Server identity pinned to the DNS SAN; connect only to a private IPv4."""
    addr = ip_address(address)
    if not private_ipv4(addr):
        raise ValueError("Private PostgreSQL IPv4 required")
    ca = Path(ca_file)
    if not ca.is_absolute() or not ca.is_file():
        raise ValueError("Trusted PostgreSQL CA file required")
    if not password or not 32 <= len(password) <= 128 or not password.isascii() or not all(c.isalnum() or c in "-_" for c in password):
        raise ValueError("Invalid PostgreSQL credential")
    if connector is None:
        import psycopg2
        connector = psycopg2.connect

    def connect():
        return connector(host=DB_HOST, hostaddr=str(addr), port=5432, dbname="careerops",
                         user=STATUS_ROLE, password=password, connect_timeout=5,
                         sslmode="verify-full", sslrootcert=str(ca), gssencmode="disable",
                         options="-c default_transaction_read_only=on",
                         application_name="careerops-dashboard")
    return connect


def build_server(repository_scope, dashboard_secret, *, port=PORT):
    if not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("Invalid port")
    class BoundedHTTPServer(ThreadingHTTPServer):
        # One idle browser connection must not block all operator reads.
        # Bound worker creation and reject excess sockets before any DB access.
        daemon_threads = True
        request_queue_size = 8

        def __init__(self, address, handler):
            self._worker_slots = BoundedSemaphore(MAX_HTTP_WORKERS)
            super().__init__(address, handler)

        def get_request(self):
            conn, address = super().get_request()
            conn.settimeout(10)
            return conn, address

        def process_request(self, request, client_address):
            if not self._worker_slots.acquire(blocking=False):
                self.shutdown_request(request)
                return
            try:
                super().process_request(request, client_address)
            except BaseException:
                self._worker_slots.release()
                raise

        def process_request_thread(self, request, client_address):
            try:
                super().process_request_thread(request, client_address)
            finally:
                self._worker_slots.release()

    return BoundedHTTPServer(("127.0.0.1", port),
                             make_dashboard_handler(repository_scope, dashboard_secret))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-address", required=True, help="Private PostgreSQL IPv4")
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise SystemExit("Run the dashboard as a dedicated non-root service user")
    db_secret = read_secret(DB_SECRET_NAME)
    dashboard_secret = read_secret(DASHBOARD_SECRET_NAME)
    if db_secret == dashboard_secret:
        raise SystemExit("Separate service credentials required")
    connect = connection_factory(args.db_address, trusted_ca_path(), db_secret)
    scope = make_read_only_scope(connect)
    # Verify a real TLS/role handshake before publishing even loopback.
    with scope() as repository:
        from careerops.dashboard_snapshot import read_dashboard
        read_dashboard(repository)
    with build_server(scope, dashboard_secret) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
