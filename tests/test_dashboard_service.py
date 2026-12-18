from contextlib import nullcontext
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch
from ipaddress import ip_address
from careerops.dashboard_service import (connection_factory, read_secret, build_server, DB_HOST,
    STATUS_ROLE, DB_SECRET_NAME, DASHBOARD_SECRET_NAME, CA_NAME, trusted_ca_path, private_ipv4)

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
