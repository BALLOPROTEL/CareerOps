"""Actual n8n -> HTTPS -> PostgreSQL status proof in disposable CI only.

The HTTP server and all generated credentials/workflows are temporary fixtures.
The API has no write route, and the n8n container receives no DB credential or
Docker socket. This is not a deployment recipe.
"""
from base64 import b64encode
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from ipaddress import ip_address, ip_network
import json
import os
from pathlib import Path
import runpy
import secrets
import ssl
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
from time import sleep
import unittest
from unittest.mock import patch
from uuid import uuid4

from test_postgres import db, quote, controls, ingest, prepare, reserve
from review_pipeline import (EXPECTED, build_fixture_review_server, counters,
                             direct_review_request, prove_review_after_gate, prove_review_blocked)
from careerops.status_http import make_status_handler
from careerops.review_http import REVIEW_PATH
from careerops.review_service import REVIEW_HOST
from careerops.review_repository import (REVIEW_ROLE, make_review_scope, review_connection_factory)
from careerops.dashboard_activity import read_activity
from careerops.dashboard_service import connection_factory, DB_HOST, build_server
from careerops.status_repository import make_read_only_scope, STATUS_ROLE
from careerops.n8n_status_bridge import (BRIDGE_HOST, BRIDGE_ROLE, bridge_connection_factory,
                                         make_bridge_scope, build_https_bridge)

T = "00000000-0000-4000-8000-000000000011"


def docker(*args, timeout=180, check=True):
    return subprocess.run(["docker", *args], text=True, capture_output=True,
                          timeout=timeout, check=check)


@unittest.skipUnless(os.environ.get("GITHUB_ACTIONS") == "true"
                     and os.environ.get("COMPOSE_PROJECT_NAME") == "careerops-j02-ci",
                     "Disposable CI only")
class N8nStatusBridgeTests(unittest.TestCase):
    def test_real_n8n_reads_real_sql_controls(self):
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{T}')")
        payload = json.dumps({"target_roles": ["DevOps"], "skills": ["Linux"],
                              "availability": "2027-09-01"})
        self.assertEqual(db(f"SELECT careerops.put_profile('{T}',{quote(payload)}::jsonb)", runtime=True), "1")
        db(f"SELECT careerops.approve_profile('{T}',1)")
        self.addCleanup(controls, T, True, 1)
        # Actual dedicated LOGIN, not SET ROLE on a privileged connection.
        # All SQL, role, wrapper and password are ephemeral CI fixtures.
        import psycopg2
        password = secrets.token_urlsafe(32)
        psql = ["docker", "compose", "-p", "careerops-j02-ci", "exec", "-T",
                 "postgres", "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
                 "-U", "postgres", "-d", "careerops"]
        # Provision the same SQL as the future operator, with NOLOGIN.
        setup = subprocess.run([*psql, "-v", f"status_tenant={T}"],
            input=Path("scripts/provision-status-reader.sql").read_text(),
            capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "Dedicated reader provisioning failed: " +
                         setup.stderr[:1000])
        self.assertEqual(db(f"SELECT count(*) FROM pg_authid WHERE rolname='{STATUS_ROLE}' "
                            "AND NOT rolcanlogin AND rolpassword IS NULL"), "1")
        # Exercise the separate bounded projection against the exact fixture tenant.
        other = str(uuid4())
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{other}')")
        ingest(other, "outside-activity", title="OUTSIDE-TENANT-FIXTURE")
        projection = Path("scripts/provision-dashboard-activity.sql").read_text()
        rejected = subprocess.run([*psql, "-v", f"status_tenant={other}"], input=projection,
                                  capture_output=True, text=True, timeout=60)
        self.assertNotEqual(rejected.returncode, 0, "Different tenant must fail")
        self.assertEqual(db("SELECT to_regprocedure('careerops.operator_dashboard_activity()') IS NULL"), "t")
        setup = subprocess.run([*psql, "-v", f"status_tenant={T}"], input=projection,
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "Activity provisioning failed: " + setup.stderr[:1000])
        self.assertEqual(db(f"SELECT count(*) FROM pg_authid WHERE rolname='{STATUS_ROLE}' "
                            "AND NOT rolcanlogin AND rolpassword IS NULL"), "1")
        # Separate bridge role, same already-qualified tenant status function.
        bridge_sql = Path("scripts/provision-n8n-status-reader.sql").read_text()
        rejected = subprocess.run([*psql, "-v", f"status_tenant={other}"], input=bridge_sql,
                                  capture_output=True, text=True, timeout=60)
        self.assertNotEqual(rejected.returncode, 0, "Different tenant must fail")
        self.assertEqual(db(f"SELECT count(*) FROM pg_roles WHERE rolname='{BRIDGE_ROLE}'"), "0")
        setup = subprocess.run([*psql, "-v", f"status_tenant={T}"], input=bridge_sql,
                               capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "Bridge provisioning failed: " + setup.stderr[:1000])
        self.assertEqual(db(f"SELECT count(*) FROM pg_authid WHERE rolname='{BRIDGE_ROLE}' "
                            "AND NOT rolcanlogin AND rolpassword IS NULL"), "1")
        db(f"INSERT INTO careerops.offers(tenant_id,canonical_key,employer,title) "
           f"SELECT '{T}',encode(sha256(convert_to('activity-fixture-'||i,'UTF8')),'hex'), "
           "'Fictional employer','Fixture offer '||i FROM generate_series(1,26) i")
        # Full synthetic documentary profile for actual review PDF generation.
        document = json.loads(Path("fixtures/cv.synthetic.json").read_text())
        document.update(name="PRIVATE-CONTACT-FIXTURE", approved=False)
        draft = json.dumps(document)
        self.assertEqual(db(f"SELECT careerops.put_cv_document('{T}',{quote(draft)}::jsonb)"), "1")
        db(f"SELECT careerops.approve_cv_document('{T}',1)")
        # Distinct approved profile and document for a second synthetic tenant.
        other_payload = json.dumps({"target_roles": ["OUTSIDE-ROLE-FIXTURE"],
                                    "skills": ["OUTSIDE-SKILL-FIXTURE"],
                                    "availability": "2027-09-01"})
        self.assertEqual(db(f"SELECT careerops.put_profile('{other}',{quote(other_payload)}::jsonb)",
                            runtime=True), "1")
        db(f"SELECT careerops.approve_profile('{other}',1)")
        other_document = {**document, "name": "OUTSIDE-CONTACT-FIXTURE"}
        self.assertEqual(db(f"SELECT careerops.put_cv_document('{other}',"
                            f"{quote(json.dumps(other_document))}::jsonb)"), "1")
        db(f"SELECT careerops.approve_cv_document('{other}',1)")
        # Separate disabled composition identity: reject wrong tenant before grants.
        review_sql = Path("scripts/provision-review-reader.sql").read_text()
        def provision_review(tenant):
            return subprocess.run([*psql, "-v", "VERBOSITY=verbose", "-v", f"review_tenant={tenant}"],
                                  input=review_sql, capture_output=True, text=True, timeout=60)
        before_identity = counters(T)
        rejected = provision_review(other)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("Review tenant must match existing qualified status wrapper", rejected.stderr)
        self.assertEqual(db("SELECT count(*) FROM pg_roles WHERE rolname='careerops_review_reader'"), "0")
        self.assertEqual(db("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace "
                            "WHERE n.nspname='careerops' AND p.proname IN "
                            "('operator_review_status','operator_review_profile','operator_review_document')"), "0")
        setup = provision_review(T)
        # This SQL and its tenant are synthetic CI fixtures; no credential,
        # approved profile payload or live data is included in this subprocess.
        # Only bounded psql diagnostics on failure, never dump SQL/stdout.
        self.assertEqual(setup.returncode, 0, "Review NOLOGIN provisioning failed: " +
                         setup.stderr[:1600])
        repeated = provision_review(T)
        self.assertNotEqual(repeated.returncode, 0, "Existing identity must not be overwritten")
        self.assertIn("Existing or partial review identity", repeated.stderr)
        self.assertEqual(db("SELECT count(*) FROM pg_authid WHERE rolname='careerops_review_reader' "
                            "AND NOT rolcanlogin AND rolpassword IS NULL"), "1")
        for wrapper, source in (
            ("operator_review_status", "simulation_status"),
            ("operator_review_profile", "approved_profile"),
            ("operator_review_document", "approved_cv_document"),
        ):
            actual = db("BEGIN READ ONLY; SET LOCAL ROLE careerops_review_reader; "
                        f"SELECT careerops.{wrapper}(); ROLLBACK;")
            self.assertTrue(json.loads(actual) == json.loads(db(f"SELECT careerops.{source}('{T}')")),
                            "Review wrapper did not return exact authorized data")
            self.assertNotIn("OUTSIDE-", actual)
        def denied_as(role, statement):
            result = subprocess.run([*psql, "-v", "VERBOSITY=verbose"],
                input=f"BEGIN READ ONLY; SET LOCAL ROLE {role}; {statement}; ROLLBACK;",
                capture_output=True, text=True, timeout=60)
            self.assertNotEqual(result.returncode, 0, "Unexpected review permission")
            self.assertIn("42501", result.stderr, "Expected actual permission denial")
        for statement in (
            f"SELECT careerops.approved_profile('{other}')",
            f"SELECT careerops.approved_cv_document('{other}')",
            f"SELECT careerops.simulation_status('{other}')",
            f"SELECT careerops.reserve_simulation('{T}',1,'{uuid4()}')",
            "SELECT * FROM careerops.cv_documents",
            "SELECT * FROM careerops.cv_artifacts",
            "SELECT last_value FROM careerops.offers_id_seq",
            "SELECT * FROM careerops.simulation_ledger",
            "SELECT careerops.operator_dashboard_activity()",
            "SELECT careerops.operator_simulation_status()",
        ):
            denied_as("careerops_review_reader", statement)
        for role in ("careerops_status_reader", "careerops_n8n_status_reader", "careerops_runtime"):
            for wrapper in ("operator_review_status", "operator_review_profile", "operator_review_document"):
                denied_as(role, f"SELECT careerops.{wrapper}()")
        self.assertEqual(counters(T), before_identity)
        print("PASS: private composition NOLOGIN, exact tenant-only approved reads, actual ACL denials; no business writes",
              flush=True)
        # Only the disposable CI cluster may enable this synthetic login.
        # Keep the fixture until encrypted backup/restore verifies that ACLs
        # survive but the login and password do not.
        setup = subprocess.run(psql,
            input=f"BEGIN; SET LOCAL password_encryption='scram-sha-256'; "
                  f"ALTER ROLE {STATUS_ROLE} LOGIN PASSWORD '{password}'; COMMIT;",
            capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "CI reader login provisioning failed")
        postgres = docker("compose", "-p", "careerops-j02-ci", "ps", "-q", "postgres").stdout.strip()
        info = json.loads(docker("inspect", postgres).stdout)[0]
        network_info = info["NetworkSettings"]["Networks"]["careerops-j02-ci_database"]
        host = network_info["IPAddress"]
        self.assertTrue(ip_address(host).is_private)
        self.assertTrue(json.loads(docker("network", "inspect",
                                     "careerops-j02-ci_database").stdout)[0]["Internal"])

        # Generate a disposable CA and a server certificate for the exact
        # service hostname. Neither key leaves this synthetic CI environment.
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        root = Path(work.name)
        ca, ca_key = root / "ca.crt", root / "ca.key"
        cert, key, csr = root / "server.crt", root / "server.key", root / "server.csr"
        ext = root / "server.ext"
        ext.write_text(f"subjectAltName=DNS:{DB_HOST}\nbasicConstraints=CA:FALSE\n"
                       "extendedKeyUsage=serverAuth\n")
        def openssl(*args):
            subprocess.run(["openssl", *map(str, args)], check=True,
                           capture_output=True, timeout=30)
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=CareerOps-CI-CA", "-keyout", ca_key, "-out", ca,
                "-addext", "basicConstraints=critical,CA:TRUE")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-subj", f"/CN={DB_HOST}", "-keyout", key, "-out", csr)
        openssl("x509", "-req", "-in", csr, "-CA", ca, "-CAkey", ca_key,
                "-CAcreateserial", "-days", "1", "-extfile", ext, "-out", cert)
        for source in (cert, key):
            docker("compose", "-p", "careerops-j02-ci", "cp", str(source),
                   "postgres:/tmp/careerops-ci-" + source.name)
        docker("compose", "-p", "careerops-j02-ci", "exec", "-T", "-u", "root",
               "postgres", "chown", "postgres:postgres",
               "/tmp/careerops-ci-server.crt", "/tmp/careerops-ci-server.key")
        docker("compose", "-p", "careerops-j02-ci", "exec", "-T", "-u", "root",
               "postgres", "chmod", "600",
               "/tmp/careerops-ci-server.crt", "/tmp/careerops-ci-server.key")
        # Restrict the dedicated CI role to TLS and the business DB. Other
        # existing CI identities keep their rules. No production config touched.
        network = json.loads(docker("network", "inspect",
                                    "careerops-j02-ci_database").stdout)[0]
        subnet = next(ip_network(c["Subnet"]) for c in network["IPAM"]["Config"]
                      if c.get("Subnet") and ip_network(c["Subnet"]).version == 4)
        self.assertTrue(subnet.is_private and ip_address(host) in subnet)
        rules = "".join(f"local all {role} reject\n"
                        f"hostssl careerops {role} {subnet} scram-sha-256\n"
                        f"host all {role} 0.0.0.0/0 reject\n"
                        f"host all {role} ::/0 reject\n"
                        for role in (STATUS_ROLE, BRIDGE_ROLE))
        # Review is a separate synthetic role bound to the exact CI host source.
        review_source = next(c["Gateway"] for c in network["IPAM"]["Config"]
                             if c.get("Subnet") and ip_network(c["Subnet"]).version == 4)
        self.assertIn(ip_address(review_source), subnet)
        rules += (f"local all {REVIEW_ROLE} reject\n"
                  f"local replication {REVIEW_ROLE} reject\n"
                  f"hostssl careerops {REVIEW_ROLE} {review_source}/32 scram-sha-256\n"
                  f"host replication {REVIEW_ROLE} 0.0.0.0/0 reject\n"
                  f"host replication {REVIEW_ROLE} ::/0 reject\n"
                  f"host all {REVIEW_ROLE} 0.0.0.0/0 reject\n"
                  f"host all {REVIEW_ROLE} ::/0 reject\n")

        subprocess.run(["docker", "compose", "-p", "careerops-j02-ci", "exec", "-T",
                        "-u", "postgres", "postgres", "sh", "-ec",
                        'umask 077; { cat; cat "$PGDATA/pg_hba.conf"; } > "$PGDATA/pg_hba.conf.ci"; '
                        'mv "$PGDATA/pg_hba.conf.ci" "$PGDATA/pg_hba.conf"'],
                       input=rules, text=True, capture_output=True, check=True, timeout=30)
        db("ALTER SYSTEM SET ssl_cert_file = '/tmp/careerops-ci-server.crt'")
        db("ALTER SYSTEM SET ssl_key_file = '/tmp/careerops-ci-server.key'")
        db("ALTER SYSTEM SET ssl = on")
        db("SELECT pg_reload_conf()")
        connect = connection_factory(host, ca, password)
        for attempt in range(10):
            try:
                connection = connect()
                break
            except psycopg2.OperationalError:
                if attempt == 9:
                    self.fail("Verified PostgreSQL TLS did not become ready")
                sleep(1)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()")
                self.assertEqual(cursor.fetchone(), (True,))
        finally:
            connection.close()
        # Independently reject plaintext, an incorrect server name and other DBs.
        tls_args = dict(host=DB_HOST, hostaddr=host, dbname="careerops",
                        user=STATUS_ROLE, password=password, connect_timeout=5,
                        sslmode="verify-full", sslrootcert=str(ca), gssencmode="disable")
        for override in ({"sslmode": "disable"}, {"host": "wrong.internal"},
                         {"dbname": "postgres"}, {"dbname": "n8n"}):
            with self.assertRaises(psycopg2.OperationalError):
                psycopg2.connect(**{**tls_args, **override})
        print("PASS: verified PostgreSQL TLS, wrong host/plaintext/other DB denied", flush=True)

        scope = make_read_only_scope(connect)
        with scope() as repository:
            self.assertTrue(repository.simulation_status()["emergency_stop"])
            observed = read_activity(repository)
            self.assertEqual(observed["offer_count"], 26)
            self.assertEqual(len(observed["offers"]), 25)
            self.assertEqual(observed["profile_versions"][0]["version"], 1)
            self.assertTrue(observed["profile_versions"][0]["approved"])
            self.assertNotIn("OUTSIDE-TENANT-FIXTURE", json.dumps(observed))
            self.assertNotIn("PRIVATE-CONTACT-FIXTURE", json.dumps(observed))

        # Test each denial with real dedicated LOGIN, without read-only mode:
        # privileges must independently deny access (not only transaction mode).
        for statement in (
            "SELECT * FROM careerops.profiles",
            "SELECT * FROM careerops.offers",
            "SELECT * FROM careerops.cv_artifacts",
            "SELECT * FROM careerops.cv_documents",
            "SELECT * FROM careerops.simulation_ledger",
            f"SELECT careerops.simulation_status('{T}'::uuid)",
            f"SELECT careerops.approved_profile('{T}'::uuid)",
            f"SELECT careerops.set_controls('{T}'::uuid,false,10)",
            f"SELECT careerops.reserve_simulation('{T}'::uuid,1::bigint,'{T}'::uuid)",
            "CREATE TABLE careerops.unauthorized(id integer)",
        ):
            connection = psycopg2.connect(**tls_args, options="-c default_transaction_read_only=off")
            try:
                with connection.cursor() as cursor:
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                        cursor.execute(statement)
            finally:
                connection.rollback()
                connection.close()
        print("PASS: dedicated SQL identity, tenant-bound status and denied writes/private reads",
              flush=True)
        # Enable only the disposable bridge identity, after verified TLS.
        bridge_password = secrets.token_urlsafe(32)
        self.assertNotEqual(bridge_password, password)
        setup = subprocess.run(psql,
            input=f"BEGIN; SET LOCAL password_encryption='scram-sha-256'; "
                  f"ALTER ROLE {BRIDGE_ROLE} LOGIN PASSWORD '{bridge_password}'; COMMIT;",
            capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "CI bridge login provisioning failed")
        bridge_connect = bridge_connection_factory(host, ca, bridge_password)
        bridge_scope = make_bridge_scope(bridge_connect)
        with bridge_scope() as repository:
            self.assertTrue(repository.simulation_status()["emergency_stop"])
            self.assertFalse(hasattr(repository, "dashboard_activity"))
        bridge_args = {**tls_args, "user": BRIDGE_ROLE, "password": bridge_password}
        for override in ({"sslmode": "disable"}, {"host": "wrong.internal"},
                         {"dbname": "postgres"}, {"dbname": "n8n"}, {"password": password}):
            with self.assertRaises(psycopg2.OperationalError):
                psycopg2.connect(**{**bridge_args, **override})
        for statement in (
            "SELECT careerops.operator_dashboard_activity()",
            "SELECT * FROM careerops.cv_documents",
            "SELECT * FROM careerops.profiles",
            f"SELECT careerops.simulation_status('{T}'::uuid)",
            f"SELECT careerops.set_controls('{T}'::uuid,false,10)",
            f"SELECT careerops.reserve_simulation('{T}'::uuid,1::bigint,'{T}'::uuid)",
            "SET ROLE careerops_status_reader",
            "CREATE TABLE careerops.unauthorized(id integer)",
        ):
            connection = psycopg2.connect(**bridge_args, options="-c default_transaction_read_only=off")
            try:
                with connection.cursor() as cursor:
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                        cursor.execute(statement)
            finally:
                connection.rollback()
                connection.close()
        print("PASS: distinct n8n SQL identity, verified TLS, dashboard/private reads and writes denied", flush=True)

        # Dedicated composition LOGIN, enabled only in the disposable CI cluster.
        review_password = secrets.token_urlsafe(32)
        self.assertNotIn(review_password, (password, bridge_password))
        setup = subprocess.run(psql,
            input=f"BEGIN; SET LOCAL password_encryption='scram-sha-256'; "
                  f"ALTER ROLE {REVIEW_ROLE} LOGIN PASSWORD '{review_password}'; COMMIT;",
            capture_output=True, text=True, timeout=60)
        self.assertEqual(setup.returncode, 0, "CI review login provisioning failed")
        review_connect = review_connection_factory(host, ca, review_password)
        review_scope = make_review_scope(review_connect, T, expected_source=review_source)
        with self.assertRaises(ValueError), make_review_scope(
                review_connect, T, expected_source="10.255.255.254" if review_source != "10.255.255.254"
                else "10.255.255.253")():
            self.fail("Unexpected source accepted by review scope")
        review_args = {**tls_args, "user": REVIEW_ROLE, "password": review_password}
        connection = review_connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT ssl, host(inet_client_addr()) FROM pg_stat_ssl "
                               "WHERE pid=pg_backend_pid()")
                self.assertEqual(cursor.fetchone(), (True, review_source))
        finally:
            connection.close()
        for override in ({"sslmode": "disable"}, {"host": "wrong.internal"},
                         {"dbname": "postgres"}, {"dbname": "n8n"}, {"password": bridge_password}):
            with self.assertRaises(psycopg2.OperationalError):
                psycopg2.connect(**{**review_args, **override})
        for statement in (
            "SELECT careerops.operator_dashboard_activity()",
            "SELECT careerops.operator_simulation_status()",
            "SELECT * FROM careerops.cv_documents",
            "SELECT * FROM careerops.cv_artifacts",
            "SELECT * FROM careerops.profiles",
            "SELECT last_value FROM careerops.offers_id_seq",
            "SELECT * FROM careerops.simulation_ledger",
            f"SELECT careerops.approved_profile('{other}')",
            f"SELECT careerops.approved_cv_document('{other}')",
            f"SELECT careerops.set_controls('{T}'::uuid,false,10)",
            f"SELECT careerops.reserve_simulation('{T}'::uuid,1::bigint,'{T}'::uuid)",
            "SET ROLE careerops_status_reader",
            "SET ROLE careerops_runtime",
            "CREATE TABLE careerops.unauthorized(id integer)",
        ):
            connection = psycopg2.connect(**review_args, options="-c default_transaction_read_only=off")
            try:
                with connection.cursor() as cursor:
                    with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                        cursor.execute(statement)
            finally:
                connection.rollback()
                connection.close()
        with review_scope() as repository:
            for source, actual in (
                ("simulation_status", repository.simulation_status()),
                ("approved_profile", repository.approved_profile()),
                ("approved_cv_document", repository._scalar(
                    "SELECT careerops.approved_cv_document(%s::uuid)", (T,))),
            ):
                self.assertTrue(actual == json.loads(db(f"SELECT careerops.{source}('{T}')")),
                                "Actual review LOGIN projection mismatch")
            self.assertTrue(repository.simulation_status()["emergency_stop"])
            controls(T, False, 1)
            try:
                self.assertFalse(repository.simulation_status()["emergency_stop"])
            finally:
                controls(T, True, 1)
            self.assertTrue(repository.simulation_status()["emergency_stop"])
        print("PASS: real review LOGIN, exact TLS source, three projections, READ COMMITTED stop recheck, ACL denials",
              flush=True)

        image = next(line.strip().split()[1] for line in Path("compose.yaml").read_text().splitlines()
                     if line.strip().startswith("image: docker.n8n.io/n8nio/n8n:"))
        digest = image.rsplit("@sha256:", 1)[-1]
        self.assertRegex(digest, r"^[a-f0-9]{64}$")
        docker("pull", image, timeout=240)

        network = "careerops-ci-gate-" + uuid4().hex[:12]
        docker("network", "create", "--internal", "--driver", "bridge", network)
        self.addCleanup(docker, "network", "rm", network)
        info = json.loads(docker("network", "inspect", network).stdout)[0]
        self.assertIs(info["Internal"], True)
        gateways = [cfg.get("Gateway") for cfg in info["IPAM"]["Config"] if cfg.get("Gateway")]
        gateway = next(g for g in gateways if ip_address(g).version == 4 and ip_address(g).is_private)

        # Dedicated ephemeral HTTPS CA, distinct from PostgreSQL CA.
        bridge_ca, bridge_ca_key = root / "bridge-ca.crt", root / "bridge-ca.key"
        bridge_cert, bridge_key, bridge_csr = root / "bridge.crt", root / "bridge.key", root / "bridge.csr"
        bridge_ext = root / "bridge.ext"
        bridge_ext.write_text(f"subjectAltName=DNS:{BRIDGE_HOST}\n"
                              "basicConstraints=critical,CA:FALSE\n"
                              "keyUsage=critical,digitalSignature,keyEncipherment\n"
                              "extendedKeyUsage=serverAuth\n"
                              "subjectKeyIdentifier=hash\n"
                              "authorityKeyIdentifier=keyid,issuer\n")
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=CareerOps-CI-Bridge-CA", "-keyout", bridge_ca_key, "-out", bridge_ca,
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-subj", f"/CN={BRIDGE_HOST}", "-keyout", bridge_key, "-out", bridge_csr)
        openssl("x509", "-req", "-in", bridge_csr, "-CA", bridge_ca, "-CAkey", bridge_ca_key,
                "-CAcreateserial", "-days", "1", "-extfile", bridge_ext, "-out", bridge_cert)
        openssl("verify", "-x509_strict", "-purpose", "sslserver",
                "-verify_hostname", BRIDGE_HOST, "-CAfile", bridge_ca, bridge_cert)
        with self.assertRaises(psycopg2.OperationalError):
            psycopg2.connect(**{**review_args, "sslrootcert": str(bridge_ca)})
        bridge_ca.chmod(0o644)
        token = secrets.token_urlsafe(32)
        responses = []

        def observe_handler(scope, secret):
            handler = make_status_handler(scope, secret)

            class ObservedHandler(handler):
                def _json(self, code, payload):
                    responses.append(code)
                    super()._json(code, payload)

            return ObservedHandler

        with patch("careerops.n8n_status_bridge.make_status_handler", side_effect=observe_handler):
            server = build_https_bridge(bridge_scope, token, address=gateway,
                                        cert_file=bridge_cert, key_file=bridge_key)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 5)
        self.addCleanup(server.shutdown)

        # Dedicated review host and CA, distinct from both database and status CA.
        # n8n receives only public CA certificates; no DB password or TLS key.
        review_ca, review_ca_key = root / "review-ca.crt", root / "review-ca.key"
        review_cert, review_key, review_csr = root / "review.crt", root / "review.key", root / "review.csr"
        review_ext = root / "review.ext"
        review_ext.write_text(bridge_ext.read_text().replace(BRIDGE_HOST, REVIEW_HOST))
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                "-subj", "/CN=CareerOps-CI-Review-CA", "-keyout", review_ca_key, "-out", review_ca,
                "-addext", "basicConstraints=critical,CA:TRUE",
                "-addext", "keyUsage=critical,keyCertSign,cRLSign",
                "-addext", "subjectKeyIdentifier=hash")
        openssl("req", "-new", "-newkey", "rsa:2048", "-nodes",
                "-subj", f"/CN={REVIEW_HOST}", "-keyout", review_key, "-out", review_csr)
        openssl("x509", "-req", "-in", review_csr, "-CA", review_ca, "-CAkey", review_ca_key,
                "-CAcreateserial", "-days", "1", "-extfile", review_ext, "-out", review_cert)
        openssl("verify", "-x509_strict", "-purpose", "sslserver",
                "-verify_hostname", REVIEW_HOST, "-CAfile", review_ca, review_cert)
        trust_bundle = root / "n8n-ca.pem"
        trust_bundle.write_bytes(bridge_ca.read_bytes() + review_ca.read_bytes())
        trust_bundle.chmod(0o644)
        review_token = secrets.token_urlsafe(32)
        self.assertNotEqual(review_token, token)
        review_responses = []
        review_now = datetime.now(timezone.utc).replace(hour=23, minute=59, second=30, microsecond=0)
        original_review_now = review_now
        review_server = build_fixture_review_server(
            review_scope, review_token, gateway, review_cert, review_key, review_responses,
            clock=lambda: review_now)
        review_thread = Thread(target=review_server.serve_forever, daemon=True)
        review_thread.start()
        self.addCleanup(review_server.server_close)
        self.addCleanup(review_thread.join, 5)
        self.addCleanup(review_server.shutdown)

        # Reuse the gate proven by independent n8n offline CI.
        factory = runpy.run_path("scripts/n8n-ci-fixtures.py")
        workflow, node = factory["workflow"], factory["node"]

        def run_case(case, secret, expected_code, allowed, *, target=BRIDGE_HOST,
                     trusted=True, review_secret=None, expected_review=None, review_trusted=True):
            responses.clear()
            review_responses.clear()
            url = f"https://{target}:{server.server_port}/v1/simulation-status"
            fixture = workflow(case, {})
            fetch = fixture["nodes"][1]
            fetch["type"] = "n8n-nodes-base.httpRequest"
            fetch["typeVersion"] = 4.2
            fetch["parameters"] = {
                "method": "GET", "url": url, "sendHeaders": True,
                "headerParameters": {"parameters": [{"name": "Authorization", "value": "Bearer " + secret}]},
                "options": {"timeout": 60000, "redirect": {"redirect": {"followRedirects": False}}},
            }
            # Replace the review-only marker with an actual authenticated
            # bodyless POST. A second IF checks the exact aggregate contract.
            review = fixture["nodes"][3]
            review["type"], review["typeVersion"] = "n8n-nodes-base.httpRequest", 4.2
            review["parameters"] = {
                "method": "POST",
                "url": f"https://{REVIEW_HOST}:{review_server.server_port}{REVIEW_PATH}",
                "sendHeaders": True,
                "headerParameters": {"parameters": [{"name": "Authorization",
                    "value": "Bearer " + (review_token if review_secret is None else review_secret)}]},
                "options": {"timeout": 60000, "redirect": {"redirect": {"followRedirects": False}}},
            }
            checks = ["Object.keys($json).length === 8"]
            checks.extend(f"$json.{key} === {json.dumps(value)}" for key, value in EXPECTED.items())
            exact = "={{ " + " && ".join(checks) + " }}"
            fixture["nodes"].extend([
                node("Review summary exact", "if", 2.2, 960, -100, {
                    "conditions": {"options": {"caseSensitive": True, "leftValue": "",
                        "typeValidation": "strict", "version": 2},
                        "conditions": [{"id": "review-check", "leftValue": exact, "rightValue": "",
                            "operator": {"type": "boolean", "operation": "true", "singleValue": True}}],
                        "combinator": "and"}, "options": {}}),
                node("Review transport pass", "set", 3.4, 1200, -180, {
                    "mode": "raw", "jsonOutput": '{"result":"CAREEROPS_REVIEW_EXACT"}', "options": {}}),
                node("Review invalid", "stopAndError", 1, 1200, -20, {
                    "errorMessage": "CAREEROPS_REVIEW_INVALID"}),
            ])
            def edge(name):
                return {"node": name, "type": "main", "index": 0}
            fixture["connections"]["Review only"] = {"main": [[edge("Review summary exact")]]}
            fixture["connections"]["Review summary exact"] = {
                "main": [[edge("Review transport pass")], [edge("Review invalid")]]}
            fixture["active"] = False
            with TemporaryDirectory() as work:
                source = Path(work) / "fixture.json"
                source.write_text(json.dumps(fixture), encoding="utf-8")
                # Only this disposable synthetic workflow is mounted, not the
                # repo or the real profile. Parent temp directory stays 0700.
                source.chmod(0o644)
                name = network + "-" + case
                trust = ["-e", "NODE_EXTRA_CA_CERTS=/fixtures/bridge-ca.crt",
                         "-v", str(trust_bundle if review_trusted else bridge_ca) + ":/fixtures/bridge-ca.crt:ro"] if trusted else []
                try:
                    result = docker("run", "--rm", "--name", name,
                        "--network", network, "--cap-drop", "ALL",
                        "--add-host", f"{BRIDGE_HOST}:{gateway}",
                        "--add-host", f"{REVIEW_HOST}:{gateway}",
                        "--add-host", f"wrong.internal:{gateway}",
                        *trust,
                        "--security-opt", "no-new-privileges",
                        "-e", "N8N_DIAGNOSTICS_ENABLED=false",
                        "-e", "N8N_VERSION_NOTIFICATIONS_ENABLED=false",
                        "-e", "N8N_TEMPLATES_ENABLED=false",
                        "-e", "N8N_COMMUNITY_PACKAGES_ENABLED=false",
                        "-e", "N8N_BLOCK_ENV_ACCESS_IN_NODE=true",
                        "-e", "N8N_BLOCK_FILE_ACCESS_TO_N8N_FILES=true",
                        "-e", 'NODES_EXCLUDE=["n8n-nodes-base.executeCommand","n8n-nodes-base.localFileTrigger","n8n-nodes-base.readWriteFile","n8n-nodes-base.code"]',
                        "-v", str(source) + ":/fixtures/workflow.json:ro",
                        "--entrypoint", "sh", image, "-ec",
                        'n8n import:workflow --input=/fixtures/workflow.json && n8n execute --id="$1"',
                        "sh", fixture["id"], check=False)
                finally:
                    docker("rm", "-f", name, check=False)
                logs = result.stdout + result.stderr
                # Do not log workflow details or generated credential.
                self.assertEqual(responses, [] if expected_code is None else [expected_code],
                                 f"{case}: unexpected HTTP responses")
                observed_codes = [code for code, _ in review_responses]
                self.assertEqual(observed_codes, [] if expected_review is None else [expected_review],
                                 f"{case}: unexpected review requests")
                if allowed:
                    self.assertEqual(result.returncode, 0, f"{case}: runtime failed")
                    self.assertEqual(review_responses, [(200, EXPECTED)])
                    self.assertTrue("CAREEROPS_REVIEW_EXACT" in logs, f"{case}: missing exact review marker")
                else:
                    self.assertNotEqual(result.returncode, 0, f"{case}: unexpectedly accepted")
                    if expected_code == 200 and expected_review is None and review_trusted:
                        self.assertTrue("CAREEROPS_GATE_BLOCKED" in logs, f"{case}: missing block marker")
                    if expected_code is None or not review_trusted:
                        # No HTTP request reached the rejected TLS listener; require actual TLS
                        # error evidence, not a workflow import/runtime error.
                        self.assertTrue(any(marker in logs.lower() for marker in
                                            ("certificate", "cert_altname", "self signed", "unable to verify", "altname", "tls")),
                                        f"{case}: no TLS rejection evidence")
                print(f"PASS: n8n -> HTTPS -> SQL {case}", flush=True)

        def reservations():
            return int(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{T}'"))

        # Independent private browser handler, same restricted DB identity,
        # different ephemeral authentication secret, loopback only.
        dashboard_password = secrets.token_urlsafe(32)
        dashboard_server = build_server(scope, dashboard_password, port=0)
        dashboard_thread = Thread(target=dashboard_server.serve_forever, daemon=True)
        dashboard_thread.start()
        self.addCleanup(dashboard_server.server_close)
        self.addCleanup(dashboard_thread.join, 5)
        self.addCleanup(dashboard_server.shutdown)
        basic = "Basic " + b64encode(("operator:" + dashboard_password).encode()).decode()

        def dashboard(expected_used, expected_text):
            conn = HTTPConnection("127.0.0.1", dashboard_server.server_port, timeout=10)
            try:
                conn.request("GET", "/dashboard", headers={"Authorization": basic})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                page = response.read().decode()
                self.assertIn(f'data-metric="reserved">{expected_used}', page)
                self.assertIn('data-metric="sent">0', page)
                self.assertIn(expected_text, page)
            finally:
                conn.close()

        self.assertEqual(reservations(), 0)
        dashboard(0, "Arrêt d’urgence actif")
        self.assertEqual(reservations(), 0)
        run_case("stopped", token, 200, False)
        prove_review_blocked(self, review_scope)
        def direct(secret):
            return direct_review_request(gateway, review_server.server_port,
                                         REVIEW_HOST, review_ca, secret)
        # Verify the review TLS identity independently before opening SQL.
        for wrong_host, wrong_ca in ((REVIEW_HOST, bridge_ca), (BRIDGE_HOST, review_ca)):
            with self.assertRaises(ssl.SSLCertVerificationError):
                direct_review_request(gateway, review_server.server_port,
                                      wrong_host, wrong_ca, review_token)
        self.assertEqual(direct(review_token), (409, {"error": "review_blocked"}))
        self.assertEqual(reservations(), 0)
        controls(T, False, 1)
        dashboard(0, "Simulation uniquement")
        before_review = counters(T)
        run_case("allowed", token, 200, True, expected_review=200)
        self.assertEqual(counters(T), before_review)
        print("PASS: actual n8n HTTPS POST -> operator-approved snapshot review, exact aggregate, zero writes",
              flush=True)
        # Independently expire the catalog on verification day 31, with a
        # snapshot only 60 seconds old. No real clock or SQL gate change.
        review_now = original_review_now + timedelta(minutes=1)
        self.assertEqual(direct(review_token), (409, {"error": "review_blocked"}))
        self.assertEqual(counters(T), before_review)
        print("PASS: operator source verification expired with fresh snapshot, zero writes", flush=True)
        review_now = original_review_now + timedelta(hours=25)
        self.assertEqual(direct(review_token), (409, {"error": "review_blocked"}))
        self.assertEqual(counters(T), before_review)
        review_now = original_review_now
        self.assertEqual(direct(review_token), (200, EXPECTED))
        self.assertEqual(counters(T), before_review)
        print("PASS: independent expired snapshot refused and fresh synthetic snapshot revalidated, zero writes",
              flush=True)
        prove_review_after_gate(self, T, review_scope)
        run_case("reviewwrongtoken", token, 200, False, review_secret=token, expected_review=401)
        self.assertEqual(direct(token), (401, {"error": "unauthorized"}))
        self.assertEqual(counters(T), before_review)
        print("PASS: status credential rejected by separate review endpoint", flush=True)
        run_case("reviewuntrusted", token, 200, False, review_trusted=False)
        self.assertEqual(counters(T), before_review)
        print("PASS: independent review HTTPS hostname and CA; status-only trust cannot reach review SQL",
              flush=True)

        self.assertEqual(reservations(), 0, "read-only review must not consume quota")
        run_case("unauthorized", "invalid-" + secrets.token_urlsafe(32), 401, False)
        run_case("wronghost", token, None, False, target="wrong.internal")
        run_case("untrusted", token, None, False, trusted=False)
        self.assertEqual(reservations(), 0)
        # Only the trusted test harness reserves a simulation.
        older_app = prepare(T, ingest(T, "n8n-http-older-application"))
        app = prepare(T, ingest(T, "n8n-http-quota"))
        self.assertLess(older_app, app)
        self.assertEqual(reserve(T, app), "simulated")
        dashboard(1, "Quota de simulation épuisé")
        run_case("quota", token, 200, False)
        prove_review_blocked(self, review_scope)
        self.assertEqual(direct(review_token), (409, {"error": "review_blocked"}))
        print("PASS: independent review endpoint rechecks stop and quota", flush=True)
        self.assertEqual(reservations(), 1)
        # Synthetic review artifact and ledger through already qualified business APIs.
        db(f"SELECT careerops.store_cv_artifacts('{T}',{app},1,1,'[\"exp1\"]'::jsonb,"
           "convert_to('%PDF-1.0 fixture','UTF8'),'PRIVATE-MESSAGE-FIXTURE')", runtime=True)
        reservation = db(f"SELECT request_id FROM careerops.reservations WHERE tenant_id='{T}' AND application_id={app}")
        db(f"SELECT careerops.record_simulated_delivery('{T}',{app},'{reservation}',1)", runtime=True)
        with scope() as repository:
            observed = read_activity(repository)
            self.assertEqual(observed["applications"][0]["status"], "simulated_not_sent")
            self.assertEqual(observed["artifact_count"], 1)
            self.assertEqual(observed["simulation_count"], 1)
            self.assertNotIn("PRIVATE-MESSAGE-FIXTURE", json.dumps(observed))
        # Exercise a late document and ledger event for an earlier application ID.
        # Trusted disposable test harness alone adjusts its synthetic daily limit.
        controls(T, False, 2)
        self.assertEqual(reserve(T, older_app), "simulated")
        db(f"SELECT careerops.store_cv_artifacts('{T}',{older_app},1,1,'[\"exp1\"]'::jsonb,"
           "convert_to('%PDF-1.0 fixture','UTF8'),'PRIVATE-MESSAGE-FIXTURE')", runtime=True)
        older_reservation = db(f"SELECT request_id FROM careerops.reservations WHERE tenant_id='{T}' AND application_id={older_app}")
        db(f"SELECT careerops.record_simulated_delivery('{T}',{older_app},'{older_reservation}',1)", runtime=True)
        with scope() as repository:
            observed = read_activity(repository)
            self.assertEqual(observed["artifact_count"], 2)
            self.assertEqual(observed["simulation_count"], 2)
            self.assertEqual([x["application_id"] for x in observed["artifacts"]], [older_app, app])
            self.assertEqual([x["application_id"] for x in observed["simulations"]], [older_app, app])
        for path, label in (("offres", "Offres"), ("candidatures", "Candidatures"),
                            ("documents", "Documents"), ("activite", "Activité")):
            conn = HTTPConnection("127.0.0.1", dashboard_server.server_port, timeout=10)
            try:
                conn.request("GET", "/dashboard/" + path, headers={"Authorization": basic})
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                page = response.read().decode()
                self.assertIn(f"<h1>{label}</h1>", page)
                self.assertNotIn("PRIVATE-MESSAGE-FIXTURE", page)
                self.assertNotIn("OUTSIDE-TENANT-FIXTURE", page)
            finally:
                conn.close()
        self.assertEqual(reservations(), 2)
        print("PASS: bounded tenant business projection, four authenticated pages, no private payload or extra reservation", flush=True)
        print("PASS: authenticated dashboard -> dedicated SQL, stopped/allowed/quota, zero extra reservations", flush=True)
        controls(T, True, 1)
        with scope() as repository:
            self.assertEqual(repository.simulation_status()["applications_sent"], 0)




