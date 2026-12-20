"""Private HTTPS read gate for n8n. Library only; no host deployment entry point."""
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from ipaddress import ip_address
from pathlib import Path
import ssl
from threading import BoundedSemaphore

from careerops.dashboard_service import DB_HOST, private_ipv4
from careerops.status_http import make_status_handler

BRIDGE_ROLE = "careerops_n8n_status_reader"
BRIDGE_HOST = "careerops-n8n-bridge.internal"
MAX_WORKERS = 4


def bridge_connection_factory(address, ca_file, password, *, connector=None):
    """Fixed identity and TLS-verified PostgreSQL transport."""
    addr = ip_address(address)
    if not private_ipv4(addr):
        raise ValueError("Private PostgreSQL IPv4 required")
    ca = Path(ca_file)
    if not ca.is_absolute() or not ca.is_file():
        raise ValueError("Trusted PostgreSQL CA file required")
    if (not isinstance(password, str) or not 32 <= len(password) <= 128
            or not password.isascii() or not all(c.isalnum() or c in "-_" for c in password)):
        raise ValueError("Invalid bridge credential")
    if connector is None:
        import psycopg2
        connector = psycopg2.connect

    def connect():
        return connector(host=DB_HOST, hostaddr=str(addr), port=5432, dbname="careerops",
                         user=BRIDGE_ROLE, password=password, connect_timeout=5,
                         sslmode="verify-full", sslrootcert=str(ca), gssencmode="disable",
                         options="-c default_transaction_read_only=on",
                         application_name="careerops-n8n-status")
    return connect


class _GateRepository:
    def __init__(self, connection):
        self._connection = connection

    def simulation_status(self):
        with self._connection.cursor() as cursor:
            cursor.execute("SELECT careerops.operator_simulation_status()")
            row = cursor.fetchone()
        if row is None:
            raise ValueError("Missing simulation status")
        return row[0]


def make_bridge_scope(connect):
    """No activity, profile, reservation or write method; always close/rollback."""
    @contextmanager
    def scope():
        connection = connect()
        try:
            if connection.autocommit is not False:
                raise ValueError("Transactional bridge connection required")
            with connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '5s'")
                cursor.execute("SET LOCAL lock_timeout = '2s'")
                cursor.execute("SET LOCAL search_path = pg_catalog")
                cursor.execute("SELECT current_user, session_user, current_setting('transaction_read_only')")
                if tuple(cursor.fetchone() or ()) != (BRIDGE_ROLE, BRIDGE_ROLE, "on"):
                    raise ValueError("Unexpected bridge connection identity")
            yield _GateRepository(connection)
        finally:
            try:
                connection.rollback()
            finally:
                connection.close()
    return scope


def build_https_bridge(repository_scope, token, *, address, cert_file, key_file, port=0):
    """Private status-only listener; no host configuration is provisioned."""
    return build_private_https_server(
        make_status_handler(repository_scope, token), address=address,
        cert_file=cert_file, key_file=key_file, port=port)


def build_private_https_server(handler, *, address, cert_file, key_file, port=0):
    """Bind only a private IPv4 or loopback, with bounded TLS handshake workers.

    The caller must provide a private certificate/key, trusted network and
    restricted egress. This helper does not provision host configuration.
    """
    addr = ip_address(address)
    if addr.version != 4 or (str(addr) != "127.0.0.1" and not private_ipv4(addr)):
        raise ValueError("Private bridge address required")
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("Invalid bridge port")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert_file, key_file)

    class BridgeServer(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 8

        def __init__(self, bind, handler):
            self._slots = BoundedSemaphore(MAX_WORKERS)
            super().__init__(bind, handler)

        def get_request(self):
            request, peer = super().get_request()
            request.settimeout(5)
            return request, peer

        def process_request(self, request, peer):
            if not self._slots.acquire(blocking=False):
                self.shutdown_request(request)
                return
            try:
                super().process_request(request, peer)
            except BaseException:
                self._slots.release()
                raise

        def process_request_thread(self, request, peer):
            try:
                # The accept loop never blocks on a TLS handshake.
                with context.wrap_socket(request, server_side=True) as secure:
                    self.finish_request(secure, peer)
            except OSError:
                # Includes malformed/aborted TLS and disconnected clients.
                pass
            except Exception:
                self.handle_error(request, peer)
            finally:
                try:
                    self.shutdown_request(request)
                finally:
                    self._slots.release()

        def handle_error(self, request, peer):
            # Do not log request details, TLS credentials or backend errors.
            pass

    return BridgeServer((str(addr), port), handler)
