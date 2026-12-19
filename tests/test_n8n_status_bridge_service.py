import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from careerops import n8n_status_bridge_service as service


class SidecarTests(unittest.TestCase):
    def test_exact_private_ipv4_config_and_no_duplicate_keys(self):
        good = b'{"app":"172.24.0.2","database":"172.25.0.2","database_source":"172.25.0.3"}'
        self.assertEqual(service.network_config(good)["database_source"], "172.25.0.3")
        for raw in (b'{}', good.replace(b"172.24.0.2", b"127.0.0.1"),
                    good.replace(b"172.25.0.3", b"8.8.8.8"),
                    good.replace(b"172.25.0.3", b"172.25.0.2"),
                    good.replace(b'"database":', b'"app":"172.24.0.3","database":'),
                    good.replace(b'"172.25.0.3"', b'1')):
            with self.subTest(raw=raw), self.assertRaises((ValueError, TypeError)):
                service.network_config(raw)

    def test_route_guard(self):
        header = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
        self.assertTrue(service.no_default_route(header + "eth0 000018AC 00000000 0001 0 0 0 00FFFFFF 0 0 0\n"))
        self.assertFalse(service.no_default_route(header + "eth0 00000000 010018AC 0003 0 0 0 00000000 0 0 0\n"))
        self.assertFalse(service.no_default_route(header, "0"*32+" 00 "+"0"*32+" 00 "+"0"*32+" 0 0 0 0 eth0\n"))

    def test_private_credential_permissions_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(service,"UID",os.geteuid()), patch.object(service,"GID",os.getegid()):
            root = Path(tmp)
            p = root / "http-token"
            p.write_bytes(b"a"*40); p.chmod(0o400); root.chmod(0o500)
            self.assertEqual(service.read_credential("http-token",root),b"a"*40)
            p.chmod(0o440)
            with self.assertRaises(ValueError): service.read_credential("http-token",root)
            root.chmod(0o700);p.unlink()
            p.symlink_to("/etc/hostname");root.chmod(0o500)
            with self.assertRaises(OSError): service.read_credential("http-token",root)
            root.chmod(0o700)

    def test_entrypoint_failure_never_has_exception_text(self):
        with patch.object(service,"runtime_guard",side_effect=ValueError("SECRET_FIXTURE")), patch("sys.stderr") as stream:
            with self.assertRaises(SystemExit) as exc: service.main()
            self.assertEqual(exc.exception.code,1)
            self.assertNotIn("SECRET_FIXTURE",str(stream.write.call_args_list))

if __name__ == "__main__":
    unittest.main()
