"""Private composition adapter; not a service, provisioner or authorization to deploy."""
from contextlib import contextmanager
from ipaddress import ip_address
from pathlib import Path
from uuid import UUID

from careerops.dashboard_service import DB_HOST, private_ipv4

REVIEW_ROLE = "careerops_review_reader"
_DOCUMENT_QUERY = "SELECT careerops.approved_cv_document(%s::uuid)"


def review_connection_factory(address, ca_file, password, *, connector=None):
    """Fixed database/role and verified TLS, using trusted operator inputs only."""
    addr = ip_address(address)
    if not private_ipv4(addr):
        raise ValueError("Private PostgreSQL IPv4 required")
    ca = Path(ca_file)
    if not ca.is_absolute() or not ca.is_file():
        raise ValueError("Trusted PostgreSQL CA file required")
    if (not isinstance(password, str) or not 32 <= len(password) <= 128
            or not password.isascii() or not all(c.isalnum() or c in "-_" for c in password)):
        raise ValueError("Invalid review credential")
    if connector is None:
        import psycopg2
        connector = psycopg2.connect

    def connect():
        return connector(host=DB_HOST, hostaddr=str(addr), port=5432, dbname="careerops",
                         user=REVIEW_ROLE, password=password, connect_timeout=5,
                         sslmode="verify-full", sslrootcert=str(ca), gssencmode="disable",
                         options="-c default_transaction_read_only=on",
                         application_name="careerops-private-review")
    return connect


class _ReviewRepository:
    def __init__(self, connection, tenant_id):
        self._connection = connection
        self._tenant_id = tenant_id

    @property
    def tenant_id(self):
        return self._tenant_id

    def _read(self, projection):
        statements = {
            "status": "SELECT careerops.operator_review_status()",
            "profile": "SELECT careerops.operator_review_profile()",
            "document": "SELECT careerops.operator_review_document()",
        }
        if projection not in statements:
            raise PermissionError("Unsupported review projection")
        with self._connection.cursor() as cursor:
            cursor.execute(statements[projection])
            row = cursor.fetchone()
        if row is None or len(row) != 1 or (row[0] is not None and not isinstance(row[0], dict)):
            raise ValueError("Invalid review projection")
        return row[0]

    def simulation_status(self):
        return self._read("status")

    def approved_profile(self):
        return self._read("profile")

    def _scalar(self, statement, params):
        # Compatibility with approved_document(). Never send supplied SQL or
        # tenant arguments to PostgreSQL; the wrapper binds the actual tenant.
        if statement != _DOCUMENT_QUERY or params != (self.tenant_id,):
            raise PermissionError("Unsupported review read")
        return self._read("document")


def make_review_scope(connect, tenant_id, *, expected_source=None):
    """A fresh bounded read-only transaction per request, never committed.

    tenant_id is trusted configuration for the existing document interface;
    the actual authorization is exclusively the SQL-side tenant binding.
    READ COMMITTED permits repeated observations of stop/quota/profile changes.
    This is not an atomic reservation or a guarantee against later changes.
    """
    trusted_tenant = str(UUID(str(tenant_id)))
    if expected_source is not None:
        addr = ip_address(expected_source)
        if not private_ipv4(addr) or str(addr) != expected_source:
            raise ValueError("Exact private review source required")

    @contextmanager
    def scope():
        connection = connect()
        try:
            if connection.autocommit is not False:
                raise ValueError("Transactional review connection required")
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED, READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '5s'")
                cursor.execute("SET LOCAL lock_timeout = '2s'")
                cursor.execute("SET LOCAL search_path = pg_catalog")
                cursor.execute("SELECT current_user, session_user, current_database(), "
                               "current_setting('transaction_read_only'), "
                               "current_setting('transaction_isolation')")
                expected = (REVIEW_ROLE, REVIEW_ROLE, "careerops", "on", "read committed")
                if tuple(cursor.fetchone() or ()) != expected:
                    raise ValueError("Unexpected review connection identity or transaction")
                if expected_source is not None:
                    cursor.execute("SELECT ssl, host(inet_client_addr()) FROM pg_catalog.pg_stat_ssl "
                                   "WHERE pid=pg_backend_pid()")
                    row = cursor.fetchone()
                    if row is None or len(row) != 2 or row[0] is not True or row[1] != expected_source:
                        raise ValueError("Unexpected review TLS source")
            yield _ReviewRepository(connection, trusted_tenant)
        finally:
            try:
                connection.rollback()
            finally:
                connection.close()
    return scope
