"""Entrypoint for the isolated status bridge qualification image.

No CLI options, no secret environment, no SQL provisioning, no write route.
Run only with the explicit private runtime contract; fail closed at startup.
"""
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import socket
import stat
import sys

from careerops.dashboard_service import private_ipv4
from careerops.n8n_status_bridge import (
    bridge_connection_factory, build_https_bridge, make_bridge_scope,
)

CREDENTIALS = Path("/run/careerops-bridge")
UID = GID = 10001
PORT = 8443
FILES = {"network.json": 1024, "postgres-password": 128, "http-token": 128,
         "postgres-ca.pem": 65536, "https-cert.pem": 65536, "https-key.pem": 65536}


def require(condition):
    if not condition:
        raise ValueError("Invalid private bridge runtime")


def _safe_info(info, *, directory=False):
    mode = stat.S_IMODE(info.st_mode)
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    return (kind(info.st_mode) and info.st_uid == UID and info.st_gid == GID
            and mode == (0o500 if directory else 0o400))


def read_credential(name, directory=CREDENTIALS):
    require(name in FILES)
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        require(_safe_info(os.fstat(fd), directory=True))
        file = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            info = os.fstat(file)
            require(_safe_info(info) and 0 < info.st_size <= FILES[name])
            data = os.read(file, FILES[name] + 1)
            require(len(data) == info.st_size and os.read(file, 1) == b"")
            return data
        finally:
            os.close(file)
    finally:
        os.close(fd)


def read_token(name):
    value = read_credential(name).decode("ascii")
    require(re.fullmatch(r"[A-Za-z0-9_-]{32,128}", value) is not None)
    return value


def network_config(data):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result)
            result[key] = value
        return result

    obj = json.loads(data, object_pairs_hook=pairs)
    require(isinstance(obj, dict) and set(obj) == {"app", "database", "database_source"})
    addresses = {}
    for key, value in obj.items():
        require(isinstance(value, str))
        addr = ip_address(value)
        require(private_ipv4(addr) and str(addr) == value)
        addresses[key] = value
    require(len(set(addresses.values())) == 3)
    return addresses


def no_default_route(ipv4, ipv6=""):
    for row in ipv4.splitlines()[1:]:
        cols = row.split()
        if len(cols) < 8 or cols[1] == "00000000":
            return False
    # Ignore the kernel's unreachable loopback IPv6 sentinel, not a real route.
    for row in ipv6.splitlines():
        cols = row.split()
        if len(cols) != 10:
            return False
        if cols[0] == "0" * 32 and cols[1] == "00" and cols[-1] != "lo":
            return False
    return True


def runtime_guard():
    require(os.geteuid() == UID and os.getegid() == GID)
    require(os.statvfs("/").f_flag & os.ST_RDONLY)
    require(os.statvfs(CREDENTIALS).f_flag & os.ST_RDONLY)
    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    require(status.get("NoNewPrivs", "").strip() == "1")
    for flag in ("CapEff", "CapPrm", "CapBnd", "CapInh", "CapAmb"):
        require(int(status[flag].strip(), 16) == 0)
    ipv6 = Path("/proc/net/ipv6_route")
    require(no_default_route(Path("/proc/net/route").read_text(), ipv6.read_text() if ipv6.is_file() else ""))


def local_address(address):
    # Binding a temporary socket verifies local ownership without sending packets.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((address, 0))


def main():
    try:
        runtime_guard()
        config = network_config(read_credential("network.json"))
        for key in ("app", "database_source"):
            local_address(config[key])
        # These are verified as regular, private files before use by libpq/TLS.
        for name in ("postgres-ca.pem", "https-cert.pem", "https-key.pem"):
            read_credential(name)
        password = read_token("postgres-password")
        token = read_token("http-token")
        require(password != token)
        connect = bridge_connection_factory(config["database"], CREDENTIALS / "postgres-ca.pem", password)
        scope = make_bridge_scope(connect)
        with build_https_bridge(scope, token, address=config["app"],
                                cert_file=CREDENTIALS / "https-cert.pem",
                                key_file=CREDENTIALS / "https-key.pem", port=PORT) as server:
            print("CareerOps isolated HTTPS reader listening", flush=True)
            server.serve_forever()
    except Exception:
        # Never reveal paths/DSN/secret values or exception text.
        print("CareerOps isolated HTTPS reader refused startup", file=sys.stderr, flush=True)
        raise SystemExit(1) from None
