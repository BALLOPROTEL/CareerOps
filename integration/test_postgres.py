"""Real PostgreSQL integration, isolated CI project only."""
import concurrent.futures
import json
import subprocess
import unittest
from uuid import uuid4
from careerops.domain import offer_key

A = "00000000-0000-4000-8000-000000000001"
B = "00000000-0000-4000-8000-000000000002"


def quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def db(sql, runtime=False, fail=False):
    if runtime:
        sql = "SET ROLE careerops_runtime; " + sql
    result = subprocess.run(
        ["docker","compose","-p","careerops-j02-ci","exec","-T","postgres","psql","-X","-qAt","-v","ON_ERROR_STOP=1","-U","postgres","-d","careerops","-c",sql],
        capture_output=True,text=True,timeout=60)
    if fail:
        if result.returncode == 0:
            raise AssertionError("Unexpected SQL success")
        return result.stderr
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.strip()


def ingest(t,ref,src="fixture",external=None,title="devops junior"):
    employer="fictional co"
    key=offer_key(t,employer,title,ref)
    return int(db("SELECT careerops.ingest_offer("+",".join(map(quote,[t,key,employer,title,ref,src,external or ref or "no-ref"]))+")",runtime=True))


def prepare(t,o,v=1,channel="portal"):
    return int(db(f"SELECT careerops.prepare_application('{t}',{o},{v},'{channel}')",runtime=True))


def reserve(t,a,r=None):
    return db(f"SELECT careerops.reserve_simulation('{t}',{a},'{r or uuid4()}')",runtime=True)


def controls(t,stop,limit=10):
    db(f"SELECT careerops.set_controls('{t}',{str(stop).lower()},{limit})")


class PostgresTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db(f"INSERT INTO careerops.tenants(id) VALUES ('{A}'),('{B}')")
        payload=json.dumps({"target_roles":["DevOps"],"skills":["Linux"],"availability":"2027-09-01"})
        for t in (A,B):
            assert db(f"SELECT careerops.put_profile('{t}',{quote(payload)}::jsonb)",runtime=True)=="1"
            db(f"SELECT careerops.approve_profile('{t}',1)")
        assert db(f"SELECT emergency_stop FROM careerops.tenants WHERE id='{A}'")=="t"
        controls(A,False)
        controls(B,False)

    def test_01_dedup_and_tenant_scope(self):
        a=ingest(A,"dedup")
        self.assertEqual(a,ingest(A,"dedup","other","mirror"))
        self.assertNotEqual(a,ingest(B,"dedup"))
        key=offer_key(A,"fictional co","devops junior","different")
        self.assertIn("source identity conflict",db(f"SELECT careerops.ingest_offer('{A}','{key}','fictional co','devops junior','different','fixture','dedup')",runtime=True,fail=True))
        bad="0"*64
        self.assertIn("canonical key mismatch",db(f"SELECT careerops.ingest_offer('{A}','{bad}','fictional co','devops junior','dedup','fixture','x')",runtime=True,fail=True))
        k=offer_key(A,"fictional co","devops junior","")
        self.assertIn("ambiguous offer",db(f"SELECT careerops.ingest_offer('{A}','{k}','fictional co','devops junior','','fixture','no-ref')",runtime=True,fail=True))
        app=prepare(A,a)
        self.assertEqual(app,prepare(A,a))
        self.assertIn("foreign key",db(f"SELECT careerops.prepare_application('{B}',{a},1,'portal')",runtime=True,fail=True))

    def test_02_profile_permissions(self):
        self.assertIn("permission denied",db(f"SELECT careerops.approve_profile('{A}',1)",runtime=True,fail=True))
        self.assertIn("permission denied",db(f"SELECT careerops.set_controls('{A}',false,10)",runtime=True,fail=True))
        self.assertIn("permission denied",db("SELECT * FROM careerops.profiles",runtime=True,fail=True))
        self.assertIn("permission denied",db("DELETE FROM careerops.audit",runtime=True,fail=True))
        self.assertIn("invalid profile",db(f"SELECT careerops.put_profile('{A}','{{}}')",runtime=True,fail=True))
        self.assertIn("check constraint",db(f"UPDATE careerops.tenants SET mode='live' WHERE id='{A}'",fail=True))
        self.assertIn("check constraint",db(f"UPDATE careerops.tenants SET live_consent=true WHERE id='{A}'",fail=True))
        self.assertIn("check constraint",db(f"SELECT careerops.set_controls('{A}',false,11)",fail=True))
        payload='{"target_roles":["DevOps"],"skills":["Linux"],"availability":"2027-10-01"}'
        v=int(db(f"SELECT careerops.put_profile('{A}',{quote(payload)}::jsonb)",runtime=True))
        o=ingest(A,"draft-check")
        self.assertIn("approved profile required",db(f"SELECT careerops.prepare_application('{A}',{o},{v},'portal')",runtime=True,fail=True))

    def test_03_concurrent_quota_and_retries(self):
        apps=[prepare(A,ingest(A,f"quota-{i}")) for i in range(24)]
        requests=[str(uuid4()) for _ in apps]
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            outcomes=list(pool.map(lambda p:reserve(A,*p),zip(apps,requests)))
        self.assertEqual(outcomes.count("simulated"),10)
        self.assertEqual(outcomes.count("quota_reached"),14)
        i=outcomes.index("simulated")
        self.assertEqual(reserve(A,apps[i],requests[i]),"already_simulated")
        self.assertEqual(reserve(A,apps[i]),"duplicate")
        self.assertIn("idempotency key conflict",db(f"SELECT careerops.reserve_simulation('{A}',{apps[(i+1)%24]},'{requests[i]}')",runtime=True,fail=True))
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}'"),"10")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{A}' AND quota_day=(clock_timestamp() AT TIME ZONE 'Europe/Paris')::date"),"10")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.audit WHERE tenant_id='{A}' AND event='simulation_reserved'"),"10")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.audit WHERE tenant_id='{A}' AND event='simulation_blocked_quota'"),"14")
        print("PASS: 24 concurrent requests, 10 simulated and 14 quota_reached",flush=True)

    def test_04_stop_and_concurrent_duplicate(self):
        a=prepare(B,ingest(B,"duplicate"))
        controls(B,True)
        self.assertEqual(reserve(B,a),"stopped")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{B}'"),"0")
        controls(B,False)
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            outcomes=list(pool.map(lambda _:reserve(B,a),range(8)))
        self.assertEqual(outcomes.count("simulated"),1)
        self.assertEqual(outcomes.count("duplicate"),7)
        controls(B,True)
        b=prepare(B,ingest(B,"stop"))
        self.assertEqual(reserve(B,b),"stopped")
        self.assertEqual(db("SELECT count(*) FROM careerops.reservations WHERE mode<>'simulation' OR outcome<>'simulated'"),"0")
        print("PASS: concurrent duplicate blocked, emergency stop enforced",flush=True)

    def test_05_isolation_and_rollback(self):
        controls(B,False)
        a=prepare(B,ingest(B,"rollback"))
        r=str(uuid4())
        self.assertIn("READ COMMITTED required",db(f"BEGIN ISOLATION LEVEL REPEATABLE READ; SET ROLE careerops_runtime; SELECT careerops.reserve_simulation('{B}',{a},'{r}'); COMMIT",fail=True))
        before=db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{B}'")
        db(f"BEGIN; SET ROLE careerops_runtime; SELECT careerops.reserve_simulation('{B}',{a},'{r}'); ROLLBACK")
        self.assertEqual(db(f"SELECT count(*) FROM careerops.reservations WHERE tenant_id='{B}'"),before)
        self.assertEqual(reserve(B,a,r),"simulated")
        controls(B,True)
        print("PASS: unsupported isolation rejected, rollback preserves quota",flush=True)

    def test_06_read_models_and_owner(self):
        profile=json.loads(db(f"SELECT careerops.approved_profile('{A}')",runtime=True))
        self.assertEqual(profile["version"],1)
        self.assertEqual(profile["data"]["availability"],"2027-09-01")
        status=json.loads(db(f"SELECT careerops.simulation_status('{A}')",runtime=True))
        self.assertEqual(status["mode"],"simulation")
        self.assertEqual(status["applications_sent"],0)
        self.assertEqual(status["simulated_today"],10)
        self.assertEqual(db("SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_roles r ON r.oid=p.proowner WHERE n.nspname='careerops' AND p.prosecdef AND r.rolsuper"),"0")
        self.assertEqual(db("SELECT count(*) FROM careerops.schema_migrations"),"1")
        print("PASS: approved profile, simulation read model and non-superuser function ownership",flush=True)
