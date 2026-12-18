"""Private operator service. Fixed loopback bind; verified PostgreSQL TLS.

Provisioning TLS, role LOGIN, credentials and process supervision are separate
operator operations. This service cannot create roles, modify controls or send.
"""
import argparse
from http.server import HTTPServer
from ipaddress import ip_address, ip_network
import os
from pathlib import Path
import stat

from careerops.dashboard_web import make_dashboard_handler
from careerops.status_repository import make_read_only_scope, STATUS_ROLE

DB_HOST = "careerops-postgres.internal"
PORT = 8765
PRIVATE_RANGES = tuple(ip_network(value) for value in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


def read_secret(path):
    """Read a regular, non-shared service credential without following links."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077:
            raise ValueError("Private credential file required")
        if info.st_uid not in (os.geteuid(), 0):
            raise ValueError("Unexpected credential owner")
        raw = stream.read(130)
    value = raw.decode("ascii").removesuffix("\n")
    if not 32 <= len(value) <= 128 or not all(c.isalnum() or c in "-_" for c in value):
        raise ValueError("Invalid service credential")
    return value


def connection_factory(address, ca_file, password, *, connector=None):
    """Server identity pinned to the DNS SAN; connect only to a private IPv4."""
    addr = ip_address(address)
    if addr.version != 4 or not any(addr in network for network in PRIVATE_RANGES):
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
    class BoundedHTTPServer(HTTPServer):
        def get_request(self):
            conn, address = super().get_request()
            conn.settimeout(10)
            return conn, address

    return BoundedHTTPServer(("127.0.0.1", port),
                             make_dashboard_handler(repository_scope, dashboard_secret))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db-address", required=True, help="Private PostgreSQL IPv4")
    parser.add_argument("--ca-file", required=True, type=Path)
    parser.add_argument("--db-secret-file", required=True, type=Path)
    parser.add_argument("--dashboard-secret-file", required=True, type=Path)
    args = parser.parse_args()
    if os.geteuid() == 0:
        raise SystemExit("Run the dashboard as a dedicated non-root service user")
    db_secret = read_secret(args.db_secret_file)
    dashboard_secret = read_secret(args.dashboard_secret_file)
    if db_secret == dashboard_secret:
        raise SystemExit("Separate service credentials required")
    connect = connection_factory(args.db_address, args.ca_file, db_secret)
    scope = make_read_only_scope(connect)
    # Verify a real TLS/role handshake before publishing even loopback.
    with scope() as repository:
        from careerops.dashboard_snapshot import read_dashboard
        read_dashboard(repository)
    with build_server(scope, dashboard_secret) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
