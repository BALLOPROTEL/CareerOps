"""Read-only PostgreSQL status adapter; not a deployed service.

The trusted connection factory must provide a fresh psycopg-compatible
connection authenticated as the dedicated status reader, never a runtime
or owner identity. A separately provisioned no-argument SQL function binds
the tenant on the database side.
"""
from contextlib import contextmanager

STATUS_ROLE = "careerops_status_reader"


class _ReadOnlyStatus:
    def __init__(self, connection):
        self._connection = connection

    def simulation_status(self):
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT careerops.operator_simulation_status()")
            row = cursor.fetchone()
        if row is None:
            raise ValueError("Missing simulation status")
        return row[0]


    def dashboard_activity(self):
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT careerops.operator_dashboard_activity()")
            row = cursor.fetchone()
        if row is None:
            raise ValueError("Missing dashboard activity")
        return row[0]


def make_read_only_scope(connect):
    """Provide one bounded read-only transaction and connection per request."""
    @contextmanager
    def scope():
        connection = connect()
        try:
            if connection.autocommit is not False:
                raise ValueError("Read-only status requires transactional connection")
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '5s'")
                cursor.execute("SET LOCAL lock_timeout = '2s'")
                cursor.execute("SET LOCAL search_path = pg_catalog")
                cursor.execute(
                    "SELECT current_user, session_user, "
                    "current_setting('transaction_read_only')"
                )
                if tuple(cursor.fetchone() or ()) != (STATUS_ROLE, STATUS_ROLE, "on"):
                    raise ValueError("Unexpected status connection identity")
            yield _ReadOnlyStatus(connection)
        finally:
            # Even a successful read must never commit a transaction. Closing
            # is mandatory even if rollback itself fails.
            try:
                connection.rollback()
            finally:
                connection.close()
    return scope

