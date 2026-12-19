import unittest
from unittest.mock import MagicMock

from careerops.status_repository import make_read_only_scope, STATUS_ROLE


class StatusRepositoryTests(unittest.TestCase):
    def connection(self, *, role=STATUS_ROLE, autocommit=False, readonly="on"):
        connection = MagicMock()
        connection.autocommit = autocommit
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(role, role, readonly), ({"mode": "simulation"},)]
        return connection, cursor

    def test_read_only_single_connection(self):
        connection, cursor = self.connection()
        factory = MagicMock(return_value=connection)
        with make_read_only_scope(factory)() as repository:
            self.assertEqual(repository.simulation_status(), {"mode": "simulation"})
            self.assertFalse(hasattr(repository, "reserve_simulation"))
        self.assertEqual([x.args[0] for x in cursor.execute.call_args_list], [
            "SET TRANSACTION READ ONLY",
            "SET LOCAL statement_timeout = '5s'",
            "SET LOCAL lock_timeout = '2s'",
            "SET LOCAL search_path = pg_catalog",
            "SELECT current_user, session_user, current_setting('transaction_read_only')",
            "SELECT careerops.operator_simulation_status()",
        ])
        factory.assert_called_once_with()
        connection.rollback.assert_called_once_with()
        connection.close.assert_called_once_with()
        connection.commit.assert_not_called()

    def test_activity_query_fixed_and_read_only(self):
        connection, cursor = self.connection()
        with make_read_only_scope(lambda: connection)() as repository:
            self.assertEqual(repository.dashboard_activity(), {"mode": "simulation"})
        self.assertEqual(cursor.execute.call_args_list[-1].args[0],
                         "SELECT careerops.operator_dashboard_activity()")
        connection.rollback.assert_called_once_with()
        connection.commit.assert_not_called()
        connection.close.assert_called_once_with()

    def test_rejects_runtime_owner_autocommit_or_non_readonly_identity(self):
        for kwargs in ({"role": "careerops_runtime"}, {"role": "postgres"},
                       {"autocommit": True}, {"readonly": "off"}):
            with self.subTest(kwargs=kwargs):
                connection, _ = self.connection(**kwargs)
                with self.assertRaises(ValueError), make_read_only_scope(lambda: connection)():
                    self.fail("Invalid connection yielded")
                connection.rollback.assert_called_once_with()
                connection.close.assert_called_once_with()
                connection.commit.assert_not_called()

    def test_backend_failure_closes(self):
        connection, cursor = self.connection()
        with self.assertRaises(RuntimeError), make_read_only_scope(lambda: connection)() as repository:
            cursor.execute.side_effect = RuntimeError("unavailable")
            repository.simulation_status()
        connection.rollback.assert_called_once_with()
        connection.close.assert_called_once_with()
        connection.commit.assert_not_called()

    def test_rollback_failure_still_closes(self):
        connection, _ = self.connection()
        connection.rollback.side_effect = RuntimeError("unavailable")
        with self.assertRaises(RuntimeError), make_read_only_scope(lambda: connection)():
            pass
        connection.close.assert_called_once_with()
        connection.commit.assert_not_called()

    def test_connection_failure_is_not_swallowed(self):
        factory = MagicMock(side_effect=RuntimeError("unavailable"))
        with self.assertRaises(RuntimeError), make_read_only_scope(factory)():
            self.fail("Unavailable connection yielded")

