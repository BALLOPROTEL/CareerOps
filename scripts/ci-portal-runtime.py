"""CI-only acceptance of the exact review-only image and the scanned PostgreSQL image.
No n8n, real profile, external source, VPS connection or deployment.
"""
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

from careerops.portal_feed import encode
import test_review_portal as fixtures
import test_smartrecruiters_public as smart_fixtures
from ci_portal_service_fixture import qualify_service

PG = "careerops-portal-ci-pg"
WEB = "careerops-portal-ci-web"
TENANT = "00000000-0000-4000-8000-000000000033"
ADDR = "10.77.0.17"
BASE = Path.cwd()


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def run(label, *cmd, data=None, check=True, timeout=120):
    try:
        r = subprocess.run(cmd, input=data, text=True, capture_output=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(label + ": invocation failed") from None
    if check and r.returncode:
        raise RuntimeError(label + f": exit {r.returncode}")
    return r


def docker(label, *args, **kw):
    return run(label, "docker", *args, **kw)


sql_count=0

def sql(statement, db="careerops", *args):
    global sql_count
    sql_count+=1
    r=docker("synthetic SQL", "exec", "-i", PG, "psql", "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-v", "VERBOSITY=sqlstate", "-U", "postgres", "-d", db, *args, data=statement, check=False)
    if r.returncode:
        code=re.search(r"ERROR:\s+([0-9A-Z]{5})\b",r.stderr)
        raise RuntimeError(f"Synthetic SQL step {sql_count}: state {code.group(1) if code else "unknown"}")
    return r.stdout.strip()


def q(value):
    return "'" + str(value).replace("'", "''") + "'"


def fingerprint():
    tables=("schema_migrations", "tenants", "profiles", "offers", "offer_sources", "applications", "reservations", "audit", "offer_observations", "cv_documents", "cv_artifacts", "simulation_ledger")
    return tuple(sql(f"SELECT encode(sha256(convert_to(coalesce(string_agg(to_jsonb(t)::text,',' ORDER BY to_jsonb(t)::text),''),'UTF8')),'hex') FROM careerops.{name} t;") for name in tables)


def main():
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("RUNNER_OS")=="Linux", "CI only")
    revision=os.environ.get("GITHUB_SHA", "")
    require(re.fullmatch(r"[a-f0-9]{40}",revision),"Invalid revision")
    out=BASE/"review-image-artifact"
    require((out/"source.revision").read_text().strip()==revision,"Source mismatch")
    expected=(out/"image.id").read_text().strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}",expected),"Image ID")
    require(docker("review image identity","image","inspect","--format","{{.Id}}","careerops-review:ci").stdout.strip()==expected,"Image mismatch")
    pg_image=json.loads(docker("resolve only PostgreSQL image","compose","config","--format","json").stdout)["services"]["postgres"]["image"]
    pg_id=docker("PostgreSQL identity","image","inspect","--format","{{.Id}}",pg_image).stdout.strip()
    require(re.fullmatch(r"sha256:[a-f0-9]{64}",pg_id),"PostgreSQL image ID")
    for name in (WEB,PG):
        require(docker("preflight names","container","inspect",name,check=False).returncode!=0,"Existing container")
    with tempfile.TemporaryDirectory(prefix="careerops-portal-ci-") as temp:
        w=Path(temp)
        os.chmod(w,0o700)
        started=[]
        try:
            docker("start disposable PG","run","-d","--pull","never","--network","none","--name",PG,"--label","careerops.portal.ci="+revision,"--restart","no","--log-driver","none","--memory","768m","--memory-swap","768m","--pids-limit","128","--shm-size","96m","--security-opt","no-new-privileges","--tmpfs","/var/lib/postgresql/data:rw,nosuid,nodev,size=384m","-e","POSTGRES_PASSWORD="+secrets.token_hex(32),pg_id)
            started.append(PG)
            pid=docker("namespace PID","inspect","--format","{{.State.Pid}}",PG).stdout.strip()
            require(re.fullmatch(r"[1-9][0-9]*",pid),"Namespace PID")
            def net(label,*args,**kw):
                return run(label,"sudo","nsenter","-t",pid,"-n",*args,**kw)
            net("loopback alias","ip","addr","add",ADDR+"/32","dev","lo")
            require(docker("network mode","inspect","--format","{{.HostConfig.NetworkMode}}",PG).stdout.strip()=="none","Unexpected network")
            require({x["ifname"] for x in json.loads(net("interface inventory","ip","-j","link","show").stdout)}=={"lo"},"External interface")
            require(net("IPv4 denial","ip","route","get","1.1.1.1",check=False).returncode!=0,"IPv4 egress")
            require(net("IPv6 denial","ip","-6","route","get","2606:4700:4700::1111",check=False).returncode!=0,"IPv6 egress")
            require(not any((json.loads(docker("no published PG port","inspect","--format","{{json .NetworkSettings.Ports}}",PG).stdout) or {}).values()),"Published DB")
            for _ in range(60):
                if docker("PG ready","exec",PG,"pg_isready","-h","127.0.0.1","-U","postgres","-d","postgres",check=False).returncode==0:break
                time.sleep(1)
            else:raise RuntimeError("PG not ready")
            sql("""CREATE ROLE careerops_owner NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE careerops_runtime NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE DATABASE careerops OWNER careerops_owner;
REVOKE ALL ON DATABASE careerops FROM PUBLIC;
GRANT CONNECT ON DATABASE careerops TO careerops_runtime;""","postgres")
            sql("REVOKE CREATE ON SCHEMA public FROM PUBLIC;")
            migration_names=("001_persistence.sql","002_offer_observations.sql","003_cv_documents.sql","004_simulation_ledger.sql")
            for name in migration_names:sql("SET ROLE careerops_owner;\n"+(BASE/"migrations"/name).read_text())
            sql(f"INSERT INTO careerops.tenants(id) VALUES ('{TENANT}');")
            profile={"target_roles":["DevOps"],"skills":["Linux"],"availability":"2027-09-01"}
            sql(f"SET ROLE careerops_runtime; SELECT careerops.put_profile('{TENANT}',{q(json.dumps(profile))}::jsonb);")
            sql(f"SELECT careerops.approve_profile('{TENANT}',1);")
            doc=json.loads((BASE/"fixtures/cv.synthetic.json").read_text())
            for v in range(1,4):
                doc.update(version=v,approved=False,name="PORTAL-SYNTHETIC-CANDIDATE")
                require(sql(f"SELECT careerops.put_cv_document('{TENANT}',{q(json.dumps(doc))}::jsonb);")==str(v),"Document version")
                sql(f"SELECT careerops.approve_cv_document('{TENANT}',{v});")
            sql(f"SELECT careerops.set_controls('{TENANT}',true,10);")
            for name,variable in (("provision-status-reader.sql","status_tenant"),("provision-dashboard-activity.sql","status_tenant"),("provision-n8n-status-reader.sql","status_tenant")):
                sql((BASE/"scripts"/name).read_text(),"careerops","-v",variable+"="+TENANT)
            # Exact stopped synthetic business-only archive for the permanent service.
            seed=w/"seed.dump"
            with seed.open("xb") as out_seed:
                result=subprocess.run(["docker","exec",PG,"pg_dump","-U","postgres","-Fc","careerops"],stdout=out_seed,stderr=subprocess.DEVNULL,timeout=90,check=False)
            require(result.returncode==0 and 0<seed.stat().st_size<10*1024*1024,"Seed dump proof")
            seed.chmod(0o600)
            sql((BASE/"scripts/provision-review-reader.sql").read_text(),"careerops","-v","review_tenant="+TENANT)
            # Reuse the repository's tested CA and certificate helper without running its integration entrypoint.
            sp=importlib.util.spec_from_file_location("ci_review_fixture",BASE/"scripts/ci-review-image-integration.py")
            helper=importlib.util.module_from_spec(sp);sys.modules[sp.name]=helper;sp.loader.exec_module(helper)
            ca,cert,key=helper.certificate(w,"portal-postgres","careerops-postgres.internal")
            hba=w/"pg_hba.conf"
            hba.write_text("local all postgres trust\nlocal all all reject\nhostssl careerops careerops_review_reader 10.77.0.17/32 scram-sha-256\nhost all all 0.0.0.0/0 reject\nhost all all ::0/0 reject\n")
            for source,name in ((cert,"server.crt"),(key,"server.key"),(hba,"pg_hba.conf")):
                docker("write TLS file into tmpfs","exec","-i","-u","postgres",PG,"sh","-eu","-c",'umask 077; dst="/var/lib/postgresql/data/$1"; cat > "$dst.new"; chmod 600 "$dst.new"; mv -f "$dst.new" "$dst"; test -s "$dst"',"sh",name,data=source.read_text())
                digest=docker("TLS file SHA","exec","-u","postgres",PG,"sha256sum","/var/lib/postgresql/data/"+name).stdout.split()[0]
                require(digest==sha256(source.read_bytes()).hexdigest(),"TLS hash mismatch")
            db_password=secrets.token_hex(32);web_password=secrets.token_hex(32)
            sql(f"SET password_encryption='scram-sha-256'; ALTER ROLE careerops_review_reader LOGIN PASSWORD '{db_password}'; ALTER SYSTEM SET ssl='on'; ALTER SYSTEM SET ssl_cert_file='server.crt'; ALTER SYSTEM SET ssl_key_file='server.key'; SELECT pg_reload_conf();")
            for _ in range(20):
                if sql("SHOW ssl;")=="on":break
                time.sleep(1)
            else:raise RuntimeError("PG TLS not ready")
            require(sql("SELECT count(*) FROM pg_hba_file_rules WHERE error IS NOT NULL;")=="0","HBA invalid")
            runtime=w/"runtime";feeds=w/"feeds";requests=w/"requests";vault=w/"vault"
            for path in (runtime,feeds,requests,vault):path.mkdir(mode=0o700)
            identity=runtime/"age-identity.key"
            run("generate fixture age identity","age-keygen","-o",str(identity))
            recipient=run("derive recipient","age-keygen","-y",str(identity)).stdout.strip()
            for name,raw in (("config.json",json.dumps({"tenant":TENANT,"collector_uid":10003,"recipient":recipient,"origin":"http://127.0.0.1:8766"})),("postgres-password",db_password),("operator-password",web_password),("postgres-ca.pem",ca.read_text())):
                (runtime/name).write_text(raw)
            for p in runtime.iterdir():p.chmod(0o400)
            # Synthetic feed fixtures, never HTTP or public collection in this CI.
            fixtures.NOW=datetime.now(timezone.utc)
            feed=feeds/"latest.json"
            feed.write_bytes(encode({"sources":{"theodo":fixtures.fixture("theodo",3),"sfeir":fixtures.fixture("sfeir",3)},"errors":{},"request":"a"*32}))
            feed.chmod(0o640)
            # Four synthetic SmartRecruiters fixtures with the actual public-source
            # verifier; no network request and no applicant data in either feed.
            smart_fixtures.STAMP=fixtures.NOW.strftime("%Y-%m-%dT%H:%M:%SZ")
            smart_feed=feeds/"latest-smartrecruiters.json"
            smart_feed.write_bytes(encode({"sources":{
                company:smart_fixtures.collect([smart_fixtures.row("1001","Junior DevOps Engineer service "+company,company=company)],[],company=company)
                for company in smart_fixtures.sr.SOURCES},"errors":{},"request":"a"*32}))
            smart_feed.chmod(0o640)
            run("runtime ownership","sudo","chown","-R","10002:10002",str(runtime),str(requests),str(vault))
            run("collector ownership","sudo","chown","-R","10003:10002",str(feeds))
            run("directory permissions","sudo","chmod","2750",str(feeds),str(requests))
            run("runtime directory permission","sudo","chmod","0500",str(runtime))
            def start_web():
                docker("start exact portal","run","-d","--pull","never","--name",WEB,"--label","careerops.portal.ci="+revision,"--network","container:"+PG,"--restart","no","--read-only","--cap-drop","ALL","--security-opt","no-new-privileges","--log-driver","none","--memory","384m","--memory-swap","384m","--pids-limit","32",*[a for path,target,mode in ((runtime,"/run/careerops-portal",",readonly"),(feeds,"/feeds",",readonly"),(requests,"/requests",""),(vault,"/vault","")) for a in ("--mount",f"type=bind,source={path},target={target}{mode}")],"--entrypoint","/usr/bin/python3",expected,"-I","-B","-c","import sys; sys.path.insert(0,'/opt/careerops'); from careerops.portal_runtime import main; main()")
                started.append(WEB)
                for _ in range(30):
                    if net("portal readiness","/usr/bin/python3","-I",str(BASE/"scripts/ci-portal-probe.py"),"ready",data=web_password,check=False).returncode==0:return
                    time.sleep(1)
                raise RuntimeError("Exact portal startup refused")
            start_web()
            # Refusal while stopped, then permission confined to this peerless clone.
            net("stopped browser gate","/usr/bin/python3","-I",str(BASE/"scripts/ci-portal-probe.py"),"stopped",data=web_password)
            marker=run("inspect public refresh marker","sudo","cat",str(requests/"refresh.json")).stdout
            require(set(json.loads(marker))=={"request","requested_at"},"Refresh marker contains unexpected fields")
            sql(f"SELECT careerops.set_controls('{TENANT}',false,10);")
            before=fingerprint()
            result=net("browser full lot","/usr/bin/python3","-I",str(BASE/"scripts/ci-portal-probe.py"),"generate",data=web_password,timeout=90).stdout.strip()
            require(re.fullmatch(r"[a-f0-9]{64}",result),"Invalid PDF proof")
            require(fingerprint()==before,"Business writes detected")
            docker("remove first portal","rm","-f",WEB);started.remove(WEB)
            start_web()
            second=net("browser restart","/usr/bin/python3","-I",str(BASE/"scripts/ci-portal-probe.py"),"reopen",data=web_password).stdout.strip()
            require(second==result,"Persistent PDFs changed")
            sql(f"SELECT careerops.set_controls('{TENANT}',true,10);")
            require(sql(f"SELECT careerops.simulation_status('{TENANT}')->>'applications_sent';")=="0","Unexpected send")
            require(sql(f"SELECT emergency_stop::text FROM careerops.tenants WHERE id='{TENANT}';")=="true","Stop not restored")
            run("stored age ciphertext","sudo","/usr/bin/python3","-I","-c",'import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); rows=c.execute("SELECT ciphertext FROM drafts").fetchall(); assert len(rows)==10 and all(x[0].startswith(b"age-encryption.org/v1\\n") and b"PORTAL-SYNTHETIC-CANDIDATE" not in x[0] for x in rows)',str(vault/"reviews.sqlite"))
            print("PASS: exact isolated portal, ten distinct PDFs from six Lever/SmartRecruiters sources, restart persistence, age ciphertext, zero business writes or submissions")
        finally:
            for name in reversed(started):docker("remove disposable service","rm","-f",name,check=False)
            # Re-own only the unique fixture directory before TemporaryDirectory cleanup.
            run("restore fixture ownership","sudo","chown","-R",f"{os.getuid()}:{os.getgid()}",temp)
            for dirpath,dirs,files in os.walk(temp):os.chmod(dirpath,0o700)
        qualify_service(seed,pg_id,expected,feed,smart_feed,BASE)


if __name__=="__main__":
    try:main()
    except Exception as exc:
        # Only bounded fixture labels, never credentials/raw response bodies.
        raise SystemExit("REFUS: "+(str(exc) if isinstance(exc,RuntimeError) else type(exc).__name__)) from None
