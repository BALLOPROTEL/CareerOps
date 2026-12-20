import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from careerops.review_repository import (
    REVIEW_ROLE, make_review_scope, review_connection_factory,
)

T = "00000000-0000-4000-8000-000000000011"
IDENTITY = (REVIEW_ROLE, REVIEW_ROLE, "careerops", "on", "read committed")


class ReviewRepositoryTests(unittest.TestCase):
    def connection(self, identity=IDENTITY, rows=(), autocommit=False):
        connection = MagicMock()
        connection.autocommit = autocommit
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [identity, *rows]
        return connection, cursor

    def assert_closed(self, connection):
        connection.rollback.assert_called_once_with()
        connection.close.assert_called_once_with()
        connection.commit.assert_not_called()

    def test_exact_three_wrappers_no_tenant_arguments(self):
        connection, cursor = self.connection(rows=[({"mode": "simulation"},),
                                                   (None,), ({"version": 3},)])
        factory = MagicMock(return_value=connection)
        with make_review_scope(factory, T)() as repo:
            self.assertEqual(repo.tenant_id, T)
            self.assertEqual(repo.simulation_status(), {"mode": "simulation"})
            self.assertIsNone(repo.approved_profile())
            self.assertEqual(repo._scalar("SELECT careerops.approved_cv_document(%s::uuid)", (T,)),
                             {"version": 3})
            self.assertFalse(hasattr(repo, "reserve_simulation"))
            self.assertFalse(hasattr(repo, "dashboard_activity"))
            with self.assertRaises(PermissionError):
                repo._scalar("DELETE FROM careerops.profiles", ())
            with self.assertRaises(PermissionError):
                repo._scalar("SELECT careerops.approved_cv_document(%s::uuid)", ("other",))
        self.assertEqual([call.args for call in cursor.execute.call_args_list][-3:], [
            ("SELECT careerops.operator_review_status()",),
            ("SELECT careerops.operator_review_profile()",),
            ("SELECT careerops.operator_review_document()",),
        ])
        self.assertEqual(cursor.execute.call_count, 8)
        factory.assert_called_once_with()
        self.assert_closed(connection)

    def test_identity_transaction_checks(self):
        for identity in (
            ("postgres", *IDENTITY[1:]),
            (IDENTITY[0], "postgres", *IDENTITY[2:]),
            (*IDENTITY[:2], "n8n", *IDENTITY[3:]),
            (*IDENTITY[:3], "off", IDENTITY[4]),
            (*IDENTITY[:4], "repeatable read"),
            None,
        ):
            with self.subTest(identity=identity):
                connection, _ = self.connection(identity)
                with self.assertRaises(ValueError), make_review_scope(lambda: connection, T)():
                    self.fail("Unsafe identity accepted")
                self.assert_closed(connection)
        connection, _ = self.connection(autocommit=True)
        with self.assertRaises(ValueError), make_review_scope(lambda: connection, T)():
            self.fail("Autocommit accepted")
        self.assert_closed(connection)

    def test_malformed_projection_closes(self):
        for row in (None, (), ([],), ({}, {})):
            connection, _ = self.connection(rows=[row])
            with self.assertRaises(ValueError), make_review_scope(lambda: connection, T)() as repo:
                repo.approved_profile()
            self.assert_closed(connection)

    def test_read_failure_and_rollback_failure_close(self):
        connection, cursor = self.connection()
        with self.assertRaises(RuntimeError), make_review_scope(lambda: connection, T)() as repo:
            cursor.execute.side_effect = RuntimeError("unavailable")
            repo.simulation_status()
        self.assert_closed(connection)
        connection, _ = self.connection()
        connection.rollback.side_effect = RuntimeError("unavailable")
        with self.assertRaises(RuntimeError), make_review_scope(lambda: connection, T)():
            pass
        self.assert_closed(connection)

    def test_invalid_tenant_rejected_before_connection(self):
        connect = MagicMock()
        with self.assertRaises(ValueError):
            make_review_scope(connect, "untrusted")
        connect.assert_not_called()

    def test_expected_source_is_enforced_on_every_connection(self):
        for row in ((False, "172.19.0.1"), (1, "172.19.0.1"), (True, "172.19.0.9"), None):
            connection, _ = self.connection(rows=[row])
            with self.assertRaises(ValueError), make_review_scope(
                    lambda: connection, T, expected_source="172.19.0.1")():
                self.fail("Unexpected source accepted")
            self.assert_closed(connection)
        connection, cursor = self.connection(rows=[(True, "172.19.0.1")])
        with make_review_scope(lambda: connection, T, expected_source="172.19.0.1")():
            pass
        self.assertIn("pg_catalog.pg_stat_ssl", cursor.execute.call_args.args[0])
        self.assert_closed(connection)
        for address in ("127.0.0.1", "8.8.8.8", "::1", "172.19.0.1/32"):
            connect = MagicMock()
            with self.assertRaises(ValueError):
                make_review_scope(connect, T, expected_source=address)
            connect.assert_not_called()

    def test_transport_fixed_and_validation(self):
        with tempfile.TemporaryDirectory() as work:
            ca = Path(work) / "ca.pem"
            ca.write_text("public test fixture")
            connector = MagicMock()
            password = "x" * 40
            factory = review_connection_factory("172.19.0.2", ca, password, connector=connector)
            self.assertIs(factory(), connector.return_value)
            connector.assert_called_once_with(
                host="careerops-postgres.internal", hostaddr="172.19.0.2",
                port=5432, dbname="careerops", user=REVIEW_ROLE, password=password,
                connect_timeout=5, sslmode="verify-full", sslrootcert=str(ca),
                gssencmode="disable", options="-c default_transaction_read_only=on",
                application_name="careerops-private-review",
            )
            for address in ("127.0.0.1", "8.8.8.8", "::1", "169.254.1.1"):
                with self.assertRaises(ValueError):
                    review_connection_factory(address, ca, password, connector=connector)
            for path, secret in ((Path("ca.pem"), password), (ca / "missing", password),
                                 (ca, "short"), (ca, password + "\n")):
                with self.assertRaises(ValueError):
                    review_connection_factory("172.19.0.2", path, secret, connector=connector)
            self.assertEqual(connector.call_count, 1)
