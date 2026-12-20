"""Private executable composition candidate. No activation or provisioning.

Run as a dedicated isolated service with immutable inputs; no acquisition,
SQL write, submission, CLI configuration, or credential environment variables.
The operator is responsible for independently controlling approval storage and
for the exact network, HBA, certificate and mount topology.
"""
from datetime import datetime, timezone
from ipaddress import ip_address
import os
from pathlib import Path
import re
import socket
import stat
import sys
from uuid import UUID

from careerops.dashboard_service import private_ipv4
from careerops.dashboard_snapshot import read_dashboard
from careerops.n8n_status_bridge_service import no_default_route
from careerops.review_policy import admit_operator_snapshot, MAX_APPROVAL_BYTES, MAX_CATALOG_BYTES
from careerops.review_repository import make_review_scope, review_connection_factory
from careerops.review_service import build_https_snapshot_review
from careerops.review_sources import decode_review_json, MAX_SNAPSHOT_BYTES

ROOT = Path("/run/careerops-review")
UID = GID = 10002
PORT = 8444
FILES = {
    "runtime": {"network.json": 1024, "postgres-password": 128, "http-token": 128,
                "postgres-ca.pem": 65536, "https-cert.pem": 65536, "https-key.pem": 65536},
    "input": {"catalog.json": MAX_CATALOG_BYTES, "snapshot.json": MAX_SNAPSHOT_BYTES},
    "approval": {"approval.json": MAX_APPROVAL_BYTES},
}


def require(condition):
    if not condition:
        raise ValueError("Invalid private review runtime")


def _readonly(fd):
    return bool(os.fstatvfs(fd).f_flag & os.ST_RDONLY)


def _private_info(info, *, directory=False):
    mode = stat.S_IMODE(info.st_mode)
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    return (kind(info.st_mode) and info.st_uid == UID and info.st_gid == GID
            and mode == (0o500 if directory else 0o400)
            and (directory or info.st_nlink == 1))


def _read_file(directory, name, limit, inodes):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        info = os.fstat(fd)
        require(_private_info(info) and _readonly(fd) and 0 < info.st_size <= limit)
        inode = (info.st_dev, info.st_ino)
        require(inode not in inodes)
        inodes.add(inode)
        with os.fdopen(fd, "rb", closefd=False) as stream:
            raw = stream.read(limit + 1)
        require(len(raw) == info.st_size)
        return raw
    finally:
        os.close(fd)


def _root_info(info):
    return (stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and info.st_gid == 0
            and stat.S_IMODE(info.st_mode) == 0o555)


def read_inputs():
    """Exact files only, no symlinks, writable mounts, shared or linked files."""
    root = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(_root_info(os.fstat(root)) and _readonly(root))
        require(set(os.listdir(root)) == set(FILES))
        result = {}
        inodes = set()
        for name, members in FILES.items():
            directory = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
            try:
                info = os.fstat(directory)
                require(_private_info(info, directory=True) and _readonly(directory))
                inode = (info.st_dev, info.st_ino)
                require(inode not in inodes and set(os.listdir(directory)) == set(members))
                inodes.add(inode)
                for filename, limit in members.items():
                    result[filename] = _read_file(directory, filename, limit, inodes)
            finally:
                os.close(directory)
        return result
    finally:
        os.close(root)


def _token(raw):
    value = raw.decode("ascii")
    require(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", value) is not None)
    return value


def network_config(raw):
    config = decode_review_json(raw, limit=1024)
    require(type(config) is dict and set(config) == {"app", "database", "database_source", "tenant_id"})
    addresses = []
    for key in ("app", "database", "database_source"):
        value = config[key]
        require(type(value) is str)
        addr = ip_address(value)
        require(private_ipv4(addr) and str(addr) == value)
        addresses.append(value)
    require(len(set(addresses)) == 3)
    require(type(config["tenant_id"]) is str and str(UUID(config["tenant_id"])) == config["tenant_id"])
    return config


def runtime_guard():
    require(os.geteuid() == UID and os.getegid() == GID and set(os.getgroups()) <= {GID})
    require(os.statvfs("/").f_flag & os.ST_RDONLY)
    # Reject ambient libpq options and TLS key logging instead of inheriting them.
    require(not any(name.startswith("PG") or name == "SSLKEYLOGFILE" for name in os.environ))
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
                  if ":" in line)
    require(status.get("NoNewPrivs", "").strip() == "1")
    for flag in ("CapEff", "CapPrm", "CapBnd", "CapInh", "CapAmb"):
        require(int(status[flag].strip(), 16) == 0)
    ipv6 = Path("/proc/net/ipv6_route")
    require(no_default_route(Path("/proc/net/route").read_text(),
                             ipv6.read_text() if ipv6.is_file() else ""))


def local_network(config):
    # Local binds and route selection only; UDP connect sends no data.
    for key in ("app", "database_source"):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.bind((config[key], 0))
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect((config["database"], 5432))
        require(probe.getsockname()[0] == config["database_source"])


def _utc_now():
    return datetime.now(timezone.utc)


def run():
    runtime_guard()
    inputs = read_inputs()
    config = network_config(inputs["network.json"])
    password, token = _token(inputs["postgres-password"]), _token(inputs["http-token"])
    require(password != token)
    # Invalid or expired approval is rejected even before SQL connectivity.
    snapshot = admit_operator_snapshot(inputs["catalog.json"], inputs["snapshot.json"],
                                       inputs["approval.json"], now=_utc_now())
    local_network(config)
    connect = review_connection_factory(config["database"], ROOT / "runtime" / "postgres-ca.pem",
                                        password)
    scope = make_review_scope(connect, config["tenant_id"], expected_source=config["database_source"])
    # Status identity, TLS, simulation and no sends must be valid at startup.
    # An active emergency stop is allowed here; requests still return 409.
    with scope() as repository:
        read_dashboard(repository)
    snapshot.offers_at(_utc_now())
    with build_https_snapshot_review(scope, snapshot, token, address=config["app"],
                                     cert_file=ROOT / "runtime" / "https-cert.pem",
                                     key_file=ROOT / "runtime" / "https-key.pem", port=PORT) as server:
        print("CareerOps isolated HTTPS composition listening", flush=True)
        server.serve_forever()


def main():
    try:
        require(len(sys.argv) == 1)
        run()
    except Exception:
        # Never log secret, path, candidate data, DSN or exception details.
        print("CareerOps isolated HTTPS composition refused startup", file=sys.stderr, flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
