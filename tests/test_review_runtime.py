from contextlib import ExitStack, redirect_stderr, redirect_stdout
from datetime import timedelta
import io
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from careerops import review_runtime as rt
from test_review_policy import approval, catalog, json_bytes
from test_review_sources import NOW, encode

CONFIG = {"app": "172.20.0.14", "database": "172.19.0.2",
          "database_source": "172.19.0.14", "tenant_id": "00000000-0000-4000-8000-000000000011"}
PASSWORD = "p" * 40
TOKEN = "t" * 40


def inputs():
    c, s = catalog(), encode()
    return {"network.json": json_bytes(CONFIG), "postgres-password": PASSWORD.encode(),
            "http-token": TOKEN.encode(), "postgres-ca.pem": b"fixture-ca",
            "https-cert.pem": b"fixture-cert", "https-key.pem": b"fixture-key",
            "catalog.json": c, "snapshot.json": s, "approval.json": approval(c, s)}


class ReviewRuntimeFilesTests(unittest.TestCase):
    def setUp(self):
        self.work = TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.expected = inputs()
        for name, members in rt.FILES.items():
            directory = self.root / name
            directory.mkdir()
            for filename in members:
                path = directory / filename
                path.write_bytes(self.expected[filename])
                path.chmod(0o400)
            directory.chmod(0o500)
        self.root.chmod(0o555)
        self.addCleanup(self.restore_permissions)
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for key, value in (("ROOT", self.root), ("UID", os.geteuid()), ("GID", os.getegid())):
            self.stack.enter_context(patch.object(rt, key, value))
        # Local test cannot mount credentials RO or set root ownership. Real
        # mode, file ownership, descriptor reads and inode checks still apply.
        self.stack.enter_context(patch.object(rt, "_root_info", return_value=True))
        self.stack.enter_context(patch.object(rt, "_readonly", return_value=True))

    def restore_permissions(self):
        self.root.chmod(0o755)
        for entry in self.root.iterdir():
            if entry.is_dir() and not entry.is_symlink():
                entry.chmod(0o700)

    def test_exact_inputs(self):
        self.assertEqual(rt.read_inputs(), self.expected)

    def test_reject_mode_and_writable_mount(self):
        path = self.root / "runtime" / "http-token"
        path.chmod(0o440)
        with self.assertRaises(ValueError):
            rt.read_inputs()
        path.chmod(0o400)
        with patch.object(rt, "_readonly", side_effect=[True, True, False]):
            with self.assertRaises(ValueError):
                rt.read_inputs()

    def test_reject_symlink_hardlink_and_extra(self):
        directory = self.root / "input"
        directory.chmod(0o700)
        path = directory / "snapshot.json"
        path.unlink()
        target = self.root / "approval" / "approval.json"
        path.symlink_to(target)
        directory.chmod(0o500)
        with self.assertRaises(OSError):
            rt.read_inputs()
        directory.chmod(0o700)
        path.unlink()
        os.link(target, path)
        directory.chmod(0o500)
        with self.assertRaises(ValueError):
            rt.read_inputs()
        directory.chmod(0o700)
        path.unlink()
        path.write_bytes(self.expected["snapshot.json"])
        path.chmod(0o400)
        (directory / "unexpected").write_text("extra")
        directory.chmod(0o500)
        with self.assertRaises(ValueError):
            rt.read_inputs()

    def test_reject_oversized_credential(self):
        path = self.root / "runtime" / "http-token"
        path.chmod(0o600)
        path.write_bytes(b"x" * 129)
        path.chmod(0o400)
        with self.assertRaises(ValueError):
            rt.read_inputs()


class ReviewRuntimeTests(unittest.TestCase):
    def test_network_identity_contract(self):
        self.assertEqual(rt.network_config(json_bytes(CONFIG)), CONFIG)
        for override in ({"app": "0.0.0.0"}, {"app": "127.0.0.1"}, {"database": "8.8.8.8"},
                         {"database_source": CONFIG["app"]}, {"tenant_id": "untrusted"},
                         {"app": "::1"}, {"extra": True}):
            with self.assertRaises(ValueError):
                rt.network_config(json_bytes({**CONFIG, **override}))
        with self.assertRaises(ValueError):
            rt.network_config(json_bytes(CONFIG).replace(b'"app":', b'"app": "172.20.0.14", "app":'))

    def test_guard_rejects_root_writable_privilege_route_and_ambient_libpq(self):
        zero = "0000000000000000"
        status = "NoNewPrivs: 1\n" + "\n".join(f"{key}: {zero}" for key in
            ("CapEff", "CapPrm", "CapBnd", "CapInh", "CapAmb"))
        route = "Iface Destination Gateway Flags RefCnt Use Metric Mask\n"
        with ExitStack() as stack:
            euid = stack.enter_context(patch.object(rt.os, "geteuid", return_value=rt.UID))
            stack.enter_context(patch.object(rt.os, "getegid", return_value=rt.GID))
            stack.enter_context(patch.object(rt.os, "getgroups", return_value=[rt.GID]))
            fs = stack.enter_context(patch.object(rt.os, "statvfs",
                                                   return_value=SimpleNamespace(f_flag=os.ST_RDONLY)))
            stack.enter_context(patch.dict(rt.os.environ, {}, clear=True))
            read = stack.enter_context(patch.object(rt.Path, "read_text",
                                  autospec=True, side_effect=lambda path: status if str(path).endswith("status")
                                  else route if str(path).endswith("/route") else ""))
            rt.runtime_guard()
            for mock, bad, good in ((euid, 0, rt.UID), (fs, SimpleNamespace(f_flag=0), SimpleNamespace(f_flag=os.ST_RDONLY))):
                mock.return_value = bad
                with self.assertRaises(ValueError):
                    rt.runtime_guard()
                mock.return_value = good
            with patch.dict(rt.os.environ, {"PGSERVICE": "unsafe"}):
                with self.assertRaises(ValueError):
                    rt.runtime_guard()
            with patch.dict(rt.os.environ, {"SSLKEYLOGFILE": "unsafe"}):
                with self.assertRaises(ValueError):
                    rt.runtime_guard()
            for bad_status, bad_route in ((status.replace("NoNewPrivs: 1", "NoNewPrivs: 0"), route),
                    (status.replace("CapEff: " + zero, "CapEff: 1"), route),
                    (status, route + "eth0 00000000 01000000 0003 0 0 0 00000000\n")):
                read.side_effect = lambda path: bad_status if str(path).endswith("status") else bad_route if str(path).endswith("/route") else ""
                with self.assertRaises(ValueError):
                    rt.runtime_guard()

    def test_local_network_expected_source_no_send(self):
        with patch.object(rt.socket, "socket") as socket_factory:
            peer = socket_factory.return_value.__enter__.return_value
            peer.getsockname.return_value = (CONFIG["database_source"], 1234)
            rt.local_network(CONFIG)
            self.assertEqual(peer.bind.call_count, 2)
            peer.connect.assert_called_once_with((CONFIG["database"], 5432))
            peer.send.assert_not_called()
            peer.getsockname.return_value = ("172.19.0.99", 1234)
            with self.assertRaises(ValueError):
                rt.local_network(CONFIG)

    def test_startup_order_valid_and_fail_closed(self):
        data = inputs()
        with ExitStack() as stack:
            stack.enter_context(patch.object(rt, "runtime_guard"))
            reader = stack.enter_context(patch.object(rt, "read_inputs", return_value=data))
            clock = stack.enter_context(patch.object(rt, "_utc_now", return_value=NOW))
            network = stack.enter_context(patch.object(rt, "local_network"))
            connect = stack.enter_context(patch.object(rt, "review_connection_factory"))
            scope = stack.enter_context(patch.object(rt, "make_review_scope"))
            status = stack.enter_context(patch.object(rt, "read_dashboard"))
            build = stack.enter_context(patch.object(rt, "build_https_snapshot_review"))
            with redirect_stdout(io.StringIO()):
                rt.run()
            connect.assert_called_once_with(CONFIG["database"], rt.ROOT / "runtime" / "postgres-ca.pem", PASSWORD)
            scope.assert_called_once_with(connect.return_value, CONFIG["tenant_id"], expected_source=CONFIG["database_source"])
            status.assert_called_once()
            self.assertEqual(build.call_args.args[2], TOKEN)
            self.assertEqual(build.call_args.kwargs["address"], CONFIG["app"])
            self.assertEqual(build.call_args.kwargs["port"], rt.PORT)
            build.return_value.__enter__.return_value.serve_forever.assert_called_once()
            for item in (network, connect, build, status, scope):
                item.reset_mock()
            reader.return_value = {**data, "approval.json": approval(data["catalog.json"], data["snapshot.json"], approved=False)}
            with self.assertRaises(PermissionError):
                rt.run()
            network.assert_not_called()
            connect.assert_not_called()
            build.assert_not_called()
            reader.return_value = {**data, "http-token": data["postgres-password"]}
            with self.assertRaises(ValueError):
                rt.run()
            connect.assert_not_called()
            reader.return_value = data
            status.side_effect = ValueError("unexpected state")
            with self.assertRaises(ValueError):
                rt.run()
            build.assert_not_called()
            status.side_effect = None
            clock.side_effect = [NOW, NOW + timedelta(hours=25)]
            with self.assertRaises(PermissionError):
                rt.run()
            build.assert_not_called()

    def test_main_sanitizes_errors_and_rejects_arguments(self):
        for args in (["review-runtime"], ["review-runtime", "--unexpected"]):
            with patch.object(rt.sys, "argv", args), patch.object(rt, "run",
                    side_effect=ValueError("private secret")) as run, redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as exc:
                    rt.main()
                self.assertEqual(exc.exception.code, 1)
                self.assertNotIn("private secret", stderr.getvalue())
                self.assertEqual(run.call_count, 1 if len(args) == 1 else 0)
