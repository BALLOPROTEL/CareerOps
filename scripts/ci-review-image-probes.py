"""Private, synthetic-only clients executed inside the qualified CI image.

This is probe code, not an installed runtime module. The runner supplies only
its isolated fixture configuration on stdin or the fixed mode on argv.
No raw exception, credential, private data or response body is logged.
"""
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import sys

sys.path.insert(0, "/opt/careerops")
STAGE = "dispatch"


def stage(name):
    global STAGE
    STAGE = name


def require(condition):
    if not condition:
        raise AssertionError("Unexpected qualification result")


def isolated():
    from careerops.n8n_status_bridge_service import no_default_route
    path = Path("/proc/net/ipv6_route")
    require(no_default_route(Path("/proc/net/route").read_text(),
                             path.read_text() if path.exists() else ""))


def https_peer():
    stage("https-route")
    isolated()
    x = json.load(sys.stdin)
    # Test intent may choose a fixed negative fixture, never an arbitrary
    # network destination, method, URL, or request body.
    require(type(x) is dict and set(x) == {"host", "method", "token", "status", "result", "body", "path"})
    require(x["host"] in ("careerops-review.internal", "wrong.internal")
            and x["method"] in ("GET", "POST") and x["path"] == "/v1/review-batch"
            and x["body"] in (None, "declared", "x"))
    from careerops.review_runtime import _token
    token = _token(x["token"].encode("ascii"))
    stage("https-trust")
    ctx = ssl.create_default_context(cafile="/fixture/ca.crt")
    # Both names are installed into the isolated peer's hosts file by the
    # CI harness; wrong.internal tests hostname verification of the same peer.
    if x["host"] == "wrong.internal":
        connection = http.client.HTTPSConnection("wrong.internal", 8444, context=ctx, timeout=10)
    else:
        connection = http.client.HTTPSConnection("careerops-review.internal", 8444, context=ctx, timeout=10)
    try:
        # Keep transport/hostname refusal distinct from application denial.
        stage("https-handshake")
        connection.connect()
        require(x["status"] is not None)
        stage("https-send")
        headers = {"Authorization": "Bearer " + token}
        if x["method"] == "GET":
            connection.request("GET", "/v1/review-batch", headers=headers)
        elif x["body"] == "declared":
            # The server rejects the framing itself; it must not wait to read
            # any bytes of an explicitly forbidden body.
            connection.request("POST", "/v1/review-batch",
                               headers={**headers, "Content-Length": "1"})
        elif x["body"] == "x":
            connection.request("POST", "/v1/review-batch", body="x", headers=headers)
        else:
            connection.request("POST", "/v1/review-batch", headers=headers)
        stage("https-response")
        try:
            response = connection.getresponse()
        except (ConnectionResetError, http.client.RemoteDisconnected):
            # Only the actual nonempty-body case may close before the client
            # reads a response: a verified TLS connection and completed send
            # are required above; the separate framing test requires exact 400.
            require(x["method"] == "POST" and x["body"] == "x" and x["status"] == 400)
        else:
            stage("https-headers")
            expected = json.dumps(x["result"], separators=(",", ":"), allow_nan=False).encode("utf-8")
            require(response.getheader("Cache-Control") == "no-store"
                    and response.getheader("Content-Type") == "application/json"
                    and response.getheader("Transfer-Encoding") is None
                    and response.status == x["status"]
                    and response.getheader("Content-Length") == str(len(expected)))
            stage("https-result")
            try:
                result = json.loads(response.read())
            except (ConnectionResetError, http.client.IncompleteRead) as exc:
                # The exact rejection headers have already arrived. A close
                # while reading the denial body cannot hide a success status.
                # If bytes are available, they must match the rejection prefix.
                require(x["method"] == "POST" and x["body"] == "x" and x["status"] == 400
                        and expected.startswith(getattr(exc, "partial", b"")))
            else:
                require(result == x["result"])
    except ssl.SSLCertVerificationError:
        require(STAGE == "https-handshake" and x["status"] is None)
    finally:
        connection.close()


def listener_denied():
    stage("database-interface")
    isolated()
    try:
        with socket.create_connection(("careerops-review-db.internal", 8444), timeout=3):
            raise AssertionError("Unexpected listener")
    except (ConnectionRefusedError, TimeoutError):
        pass


def alternate_source():
    stage("alternate-source")
    isolated()
    import psycopg2
    from careerops.dashboard_service import DB_HOST
    from careerops.review_repository import REVIEW_ROLE
    try:
        connection = psycopg2.connect(host=DB_HOST,
            dbname="careerops", user=REVIEW_ROLE, password=sys.stdin.read(),
            sslmode="verify-full", sslrootcert="/fixture/ca.crt",
            connect_timeout=5, gssencmode="disable")
    except psycopg2.OperationalError as exc:
        require("pg_hba.conf rejects connection" in str(exc))
    else:
        connection.close()
        raise AssertionError("Unexpected SQL access")


def expect_connection_denial(args, override, *, hba=None):
    import psycopg2
    try:
        connection = psycopg2.connect(**{**args, **override})
    except psycopg2.OperationalError as exc:
        if hba:
            require(hba in str(exc))
    else:
        connection.close()
        raise AssertionError("Unexpected SQL access")


def sql_transport():
    stage("sql-runtime-guard")
    from careerops import review_runtime as rt
    from careerops.review_repository import review_connection_factory, make_review_scope, REVIEW_ROLE
    from careerops.dashboard_service import DB_HOST
    from careerops.cv_store import approved_document
    import psycopg2
    rt.runtime_guard()
    stage("sql-inputs")
    data = rt.read_inputs()
    config = rt.network_config(data["network.json"])
    credential = rt._token(data["postgres-password"])
    ca = rt.ROOT / "runtime/postgres-ca.pem"
    factory = review_connection_factory(config["database"], ca, credential)
    scope = make_review_scope(factory, config["tenant_id"], expected_source=config["database_source"])
    stage("sql-positive-connection")
    with scope() as repository:
        stage("sql-status")
        require(repository.simulation_status()["emergency_stop"] is True)
        stage("sql-profile")
        require(repository.approved_profile()["version"] == 1)
        stage("sql-document")
        require(approved_document(repository).name == "PRIVATE-CONTACT-FIXTURE")
    args = dict(host=DB_HOST, hostaddr=config["database"], port=5432, dbname="careerops",
                user=REVIEW_ROLE, password=credential, connect_timeout=5, sslmode="verify-full",
                sslrootcert=str(ca), gssencmode="disable")
    for name, override in (
        ("plaintext", {"sslmode": "disable"}),
        ("wrong-host", {"host": "wrong.internal"}),
        ("wrong-ca", {"sslrootcert": str(rt.ROOT / "runtime/https-cert.pem")}),
        ("other-database", {"dbname": "postgres"}),
        ("n8n-database", {"dbname": "n8n"}),
        ("wrong-credential", {"password": secrets.token_urlsafe(32)}),
    ):
        stage("sql-" + name)
        expect_connection_denial(args, override)
    for name, override in (
        ("other-role", {"user": "postgres"}),
        ("runtime-role", {"user": "careerops_runtime"}),
        ("status-role", {"user": "careerops_status_reader"}),
        ("physical-replication", {"replication": "true", "dbname": "replication"}),
    ):
        stage("hba-" + name)
        reason = ("pg_hba.conf rejects replication connection" if name == "physical-replication"
                  else "pg_hba.conf rejects connection")
        expect_connection_denial(args, override, hba=reason)
    for name, statement in (
        ("documents", "SELECT * FROM careerops.cv_documents"),
        ("profiles", "SELECT * FROM careerops.profiles"),
        ("ledger", "SELECT * FROM careerops.simulation_ledger"),
        ("activity", "SELECT careerops.operator_dashboard_activity()"),
        ("other-role", "SET ROLE careerops_runtime"),
        ("create", "CREATE TABLE careerops.unauthorized(id integer)"),
    ):
        stage("acl-" + name)
        connection = psycopg2.connect(**args, options="-c default_transaction_read_only=off")
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT ssl,host(inet_client_addr()) FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                require(cursor.fetchone() == (True, config["database_source"]))
                try:
                    cursor.execute(statement)
                except psycopg2.errors.InsufficientPrivilege:
                    pass
                else:
                    raise AssertionError("Unexpected SQL privilege")
        finally:
            connection.rollback()
            connection.close()


def main():
    probes = {"https": https_peer, "listener": listener_denied,
              "alternate": alternate_source, "sql": sql_transport}
    mode = sys.argv[1]
    require(len(sys.argv) == 2 and mode in probes)
    if mode != "sql":
        stage("peer-runtime-guard")
        from careerops.review_runtime import runtime_guard
        runtime_guard()
    probes[mode]()
    print("PASS_PROBE:" + mode, flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("REFUS_PROBE:" + STAGE + ":" + type(exc).__name__, flush=True)
        raise SystemExit(1) from None
