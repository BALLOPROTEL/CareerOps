from contextlib import nullcontext
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock
from careerops.dashboard_service import connection_factory, read_secret, build_server, DB_HOST, STATUS_ROLE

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
        with TemporaryDirectory() as work:
            p = Path(work) / "secret"
            p.write_text(SECRET + "\n")
            p.chmod(0o600)
            self.assertEqual(read_secret(p), SECRET)
            link = Path(work) / "link"
            link.symlink_to(p)
            with self.assertRaises(OSError):
                read_secret(link)
            p.chmod(0o644)
            with self.assertRaises(ValueError):
                read_secret(p)

    def test_server_is_loopback_only(self):
        with build_server(lambda: nullcontext(None), SECRET, port=0) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
