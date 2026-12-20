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
    stage("https-trust")
    ctx = ssl.create_default_context(cafile="/fixture/ca.crt")
    connection = http.client.HTTPSConnection(x["host"], 8444, context=ctx, timeout=10)
    try:
        connection.request(x["method"], x["path"], body=x["body"],
                           headers={"Authorization": "Bearer " + x["token"]})
        response = connection.getresponse()
        stage("https-result")
        result = json.loads(response.read(4096))
        require(x["status"] is not None and response.getheader("Cache-Control") == "no-store"
                and response.status == x["status"] and result == x["result"])
    except ssl.SSLCertVerificationError:
        require(x["status"] is None)
    finally:
        connection.close()


def listener_denied():
    stage("database-interface")
    isolated()
    try:
        with socket.create_connection((sys.argv[2], 8444), timeout=3):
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
        connection = psycopg2.connect(host=DB_HOST, hostaddr=sys.argv[2],
            dbname="careerops", user=REVIEW_ROLE, password=sys.stdin.read(),
            sslmode="verify-full", sslrootcert="/fixture/ca.crt",
            connect_timeout=5, gssencmode="disable")
    except psycopg2.OperationalError as exc:
        require("pg_hba.conf rejects connection" in str(exc))
    else:
        connection.close()
        raise AssertionError("Unexpected SQL access")


def expect_connection_denial(args, override, *, hba=False):
    import psycopg2
    try:
        connection = psycopg2.connect(**{**args, **override})
    except psycopg2.OperationalError as exc:
        if hba:
            require("pg_hba.conf rejects connection" in str(exc))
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
        expect_connection_denial(args, override, hba=True)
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
    require(mode in probes)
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
