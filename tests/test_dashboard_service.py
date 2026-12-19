from base64 import b64encode
from contextlib import nullcontext
from http.client import HTTPConnection
from queue import Queue
import socket
from threading import Thread
import os
import stat
import struct
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from ipaddress import ip_address
from careerops.dashboard_service import (connection_factory, read_secret, build_server, DB_HOST,
    STATUS_ROLE, DB_SECRET_NAME, DASHBOARD_SECRET_NAME, CA_NAME, trusted_ca_path, private_ipv4,
    _service_only_access, MAX_HTTP_WORKERS)

SECRET = "fixture_" + "x" * 40


class ServiceTests(unittest.TestCase):
    def test_verified_tls_and_fixed_role(self):
        with TemporaryDirectory() as work:
            ca = Path(work) / "ca.pem"
            ca.write_text("synthetic")
            driver = MagicMock()
            factory = connection_factory("172.18.0.2", ca, SECRET, connector=driver)
            factory()
            args = driver.call_args.kwargs
            self.assertEqual(args["host"], DB_HOST)
            self.assertEqual(args["hostaddr"], "172.18.0.2")
            self.assertEqual(args["sslmode"], "verify-full")
            self.assertEqual(args["sslrootcert"], str(ca))
            self.assertEqual(args["gssencmode"], "disable")
            self.assertEqual(args["user"], STATUS_ROLE)
            self.assertEqual(args["dbname"], "careerops")
            self.assertEqual(args["connect_timeout"], 5)
            self.assertIn("default_transaction_read_only=on", args["options"])

    def test_reject_public_loopback_and_missing_ca(self):
        with TemporaryDirectory() as work:
            ca = Path(work) / "ca.pem"
            ca.write_text("synthetic")
            for address in ("8.8.8.8", "127.0.0.1", "::1", "169.254.1.1", "100.64.0.1"):
                with self.subTest(address=address), self.assertRaises(ValueError):
                    connection_factory(address, ca, SECRET, connector=MagicMock())
            with self.assertRaises(ValueError):
                connection_factory("172.18.0.2", ca.with_name("missing"), SECRET, connector=MagicMock())

    def test_secret_permissions_and_symlinks(self):
        with TemporaryDirectory() as work, patch(
                "careerops.dashboard_service.CREDENTIAL_DIRECTORY", Path(work)):
            p = Path(work) / DB_SECRET_NAME
            p.write_text(SECRET + "\n")
            p.chmod(0o600)
            self.assertEqual(read_secret(DB_SECRET_NAME), SECRET)
            link = Path(work) / DASHBOARD_SECRET_NAME
            link.symlink_to(p)
            with self.assertRaises(OSError):
                read_secret(DASHBOARD_SECRET_NAME)
            p.chmod(0o644)
            with self.assertRaises(ValueError):
                read_secret(DB_SECRET_NAME)
            for name in ("../../etc/shadow", "/etc/passwd", "unknown", CA_NAME):
                with self.subTest(name=name), self.assertRaises(ValueError):
                    read_secret(name)
            Path(work).chmod(0o777)
            with self.assertRaises(ValueError):
                read_secret(DB_SECRET_NAME)

    def test_ca_fixed_name_and_no_symlink(self):
        with TemporaryDirectory() as work, patch(
                "careerops.dashboard_service.CREDENTIAL_DIRECTORY", Path(work)):
            ca = Path(work) / CA_NAME
            ca.write_text("synthetic")
            ca.chmod(0o400)
            self.assertEqual(trusted_ca_path(), ca)
            ca.chmod(0o666)
            with self.assertRaises(ValueError):
                trusted_ca_path()
            ca.unlink()
            ca.symlink_to("/etc/passwd")
            with self.assertRaises(ValueError):
                trusted_ca_path()

    def test_systemd_254_acl_is_not_ordinary_group_read(self):
        uid = 12345
        undefined = 0xFFFFFFFF

        def acl(owner, named, mask, *, group=0, other=0, named_uid=uid):
            return struct.pack("<I", 2) + b"".join(
                struct.pack("<HHI", tag, perm, identity)
                for tag, perm, identity in (
                    (1, owner, undefined), (2, named, named_uid),
                    (4, group, undefined), (16, mask, undefined),
                    (32, other, undefined),
                )
            )

        file = SimpleNamespace(st_mode=stat.S_IFREG | 0o440, st_uid=0)
        directory = SimpleNamespace(st_mode=stat.S_IFDIR | 0o550, st_uid=0)
        with patch("careerops.dashboard_service.os.geteuid", return_value=uid), patch(
                "careerops.dashboard_service.os.fstatvfs",
                return_value=SimpleNamespace(f_flag=os.ST_RDONLY)), patch(
                "careerops.dashboard_service.os.getxattr") as get_acl:
            get_acl.return_value = acl(4, 4, 4)
            self.assertTrue(_service_only_access(10, file))
            get_acl.return_value = acl(5, 5, 5)
            self.assertTrue(_service_only_access(10, directory, directory=True))
            for bad in (acl(4, 4, 4, group=4), acl(4, 4, 4, other=4),
                        acl(4, 4, 4, named_uid=uid+1), acl(4, 4, 4)+b"extra",
                        acl(4, 4, 0), b"", b"malformed"):
                get_acl.return_value = bad
                self.assertFalse(_service_only_access(10, file))
            get_acl.side_effect = OSError("ACL not available")
            self.assertFalse(_service_only_access(10, file))
            get_acl.side_effect = None
            get_acl.return_value = acl(4, 4, 4)
            file.st_uid = uid
            self.assertFalse(_service_only_access(10, file))
            file.st_uid = 0
            file.st_mode = stat.S_IFREG | 0o444
            self.assertFalse(_service_only_access(10, file))
            file.st_mode = stat.S_IFREG | 0o460
            self.assertFalse(_service_only_access(10, file))
            file.st_mode = stat.S_IFREG | 0o440
            with patch("careerops.dashboard_service.os.fstatvfs",
                       return_value=SimpleNamespace(f_flag=0)):
                self.assertFalse(_service_only_access(10, file))

    def test_directory_must_deny_other_users(self):
        with TemporaryDirectory() as work, patch(
                "careerops.dashboard_service.CREDENTIAL_DIRECTORY", Path(work)):
            p = Path(work) / DB_SECRET_NAME
            p.write_text(SECRET)
            p.chmod(0o600)
            Path(work).chmod(0o755)
            with self.assertRaises(ValueError):
                read_secret(DB_SECRET_NAME)

    def test_rfc1918_boundaries(self):
        for address in ("10.0.0.1", "10.255.255.254", "172.16.0.1",
                        "172.31.255.254", "192.168.0.1", "192.168.255.254"):
            self.assertTrue(private_ipv4(ip_address(address)), address)
        for address in ("9.255.255.255", "11.0.0.0", "172.15.255.255",
                        "172.32.0.0", "192.167.255.255", "192.169.0.0",
                        "192.0.2.1", "127.0.0.1", "fc00::1"):
            self.assertFalse(private_ipv4(ip_address(address)), address)

    def test_server_is_loopback_only(self):
        with build_server(lambda: nullcontext(None), SECRET, port=0) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")


class ConcurrentServiceTests(unittest.TestCase):
    def setUp(self):
        self.repository = MagicMock()
        self.repository.simulation_status.return_value = {
            "mode": "simulation", "quota_day": "2026-12-19",
            "emergency_stop": True, "daily_limit": 10,
            "simulated_today": 0, "applications_sent": 0,
        }
        self.scope = MagicMock(side_effect=lambda: nullcontext(self.repository))
        self.server = build_server(self.scope, SECRET, port=0)
        self.accepted = Queue()
        self.released = Queue()
        dispatch = self.server.process_request
        handle = self.server.process_request_thread

        def observe_dispatch(request, address):
            dispatch(request, address)
            self.accepted.put(address)

        def observe_handle(request, address):
            try:
                handle(request, address)
            finally:
                self.released.put(address)

        self.server.process_request = observe_dispatch
        self.server.process_request_thread = observe_handle
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def idle_connection(self):
        sock = socket.create_connection(self.server.server_address, timeout=2)
        self.addCleanup(sock.close)
        self.assertEqual(self.accepted.get(timeout=2), sock.getsockname())
        return sock

    def request(self, auth):
        conn = HTTPConnection(*self.server.server_address, timeout=2)
        try:
            conn.request("GET", "/dashboard", headers={"Authorization": auth})
            response = conn.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, response.read()
        finally:
            conn.close()

    def test_idle_socket_does_not_block_authenticated_or_denied_reads(self):
        idle = self.idle_connection()
        self.assertEqual(self.request("Basic invalid")[0], 401)
        self.scope.assert_not_called()
        auth = "Basic " + b64encode(("operator:" + SECRET).encode()).decode()
        code, page = self.request(auth)
        self.assertEqual(code, 200)
        self.assertIn(b'data-metric="sent">0', page)
        self.scope.assert_called_once_with()
        idle.close()

    def test_saturated_workers_reject_excess_and_recover(self):
        self.assertEqual(MAX_HTTP_WORKERS, 4)
        idle = [self.idle_connection() for _ in range(MAX_HTTP_WORKERS)]
        excess = self.idle_connection()
        try:
            self.assertEqual(excess.recv(1), b"")
        except ConnectionResetError:
            pass  # Both orderly close and reset deny excess sockets.
        self.scope.assert_not_called()
        first = idle[0].getsockname()
        idle[0].close()
        self.assertEqual(self.released.get(timeout=2), first)
        self.assertEqual(self.request("Basic invalid")[0], 401)
        self.scope.assert_not_called()
