"""Offline portal acceptance: actual PDF renderer on synthetic profile, HTTP forms,
persistence, fail-closed controls. No employer calls or VPS access."""
import base64
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from hashlib import sha256
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import sys
import shutil
import subprocess
import tempfile
from threading import Thread
import unittest
from urllib.parse import urlencode

from careerops import lever_public as lever
from careerops.portal_feed import verify_source, stamp, digest
from careerops.portal_vault import AgeCipher, ReviewVault
from careerops.review_portal import ReviewPortal, build_portal_server, offer_key, occupational_check
from careerops.discovery import Offer
from test_review_batch import ReadRepository

NOW=datetime(2026,12,26,15,tzinfo=timezone.utc)
PASSWORD=secrets.token_urlsafe(32)

def fixture(slug="theodo",count=10):
    key,values=lever.FILTERS[slug]
    rows=[{"id":f"{slug}-{i}","text":f"Junior DevOps Engineer service {slug} {i}","descriptionPlain":f"Linux Docker production service {i}",
           "hostedUrl":f"https://jobs.lever.co/{slug}/{i}",
           "categories":{key:values[0],"location":"Paris","commitment":"CDI"}} for i in range(count)]
    ts=stamp(NOW-timedelta(seconds=10))
    raw=lever.encode_snapshot(slug,rows,ts)
    pages=[]
    for offset in range(0,count,10):
        part=rows[offset:offset+10]; b=json.dumps(part).encode()
        query=f"/v0/postings/{slug}?"+urlencode([("mode","json"),*((key,v) for v in values),("skip",offset),("limit",10)])
        pages.append({"query":query,"observed_at":ts,"count":len(part),"sha256":digest(b),"payload":base64.b64encode(b).decode()})
    b=b"[]"
    pages.append({"query":f"/v0/postings/{slug}?"+urlencode([("mode","json"),*((key,v) for v in values),("skip",count),("limit",10)]),
                  "observed_at":ts,"count":0,"sha256":digest(b),"payload":base64.b64encode(b).decode()})
    return {"snapshot":base64.b64encode(raw).decode(),"sha256":digest(raw),"count":count,"observed_at":ts,"pages":pages,
            "proof":{"host":lever.HOST,"allowed_ipv4":"8.8.8.8","negative_control":True,"tls_verified":True,"verified_at":ts}}

class TestCipher:
    """Storage-flow double only. Real age exercised separately where installed."""
    def encrypt(self,raw):return b"fixture-ciphertext\n"+base64.b64encode(raw)
    def decrypt(self,raw):
        assert raw.startswith(b"fixture-ciphertext\n")
        return base64.b64decode(raw.split(b"\n",1)[1],validate=True)

class Inbox:
    def __init__(self):
        self.items={"theodo":fixture("theodo",6),"sfeir":fixture("sfeir",4)}
        self.requested=False
    def read(self,now):
        inputs={}; snaps={}
        for slug,item in self.items.items():
            inputs[slug],snaps[slug]=verify_source(slug,item,now)
        return inputs,snaps,{}
    def refresh(self): self.requested=True

@contextmanager
def repo_scope(repo):
    yield repo

class CollectorUnitTests(unittest.TestCase):
    def test_isolated_python_import_from_trusted_install_path(self):
        root=Path(__file__).resolve().parents[1]
        spec=importlib.util.spec_from_file_location("collector_unit",root/"scripts/render-portal-collector-unit.py")
        module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        unit=module.render("8.8.8.8",10003)
        command=shlex.split(next(line.removeprefix("ExecStart=") for line in unit.splitlines() if line.startswith("ExecStart=")))
        self.assertEqual(command[1:4],["-I","-B","-c"])
        self.assertEqual(command[4],"import sys; sys.path.insert(0,'/opt/careerops-review'); from careerops.portal_feed import main; main()")
        self.assertIn("IPAddressDeny=any",unit)
        self.assertIn("IPAddressAllow=8.8.8.8/32",unit)
        # Execute the generated import with the test checkout as the trusted
        # source directory. --help exits before any collection or filesystem write.
        command[0]=sys.executable
        command[4]=command[4].replace("'/opt/careerops-review'",repr(str(root)))
        with tempfile.TemporaryDirectory() as cwd:
            result=subprocess.run([*command[:5],"--help"],cwd=cwd,env={**os.environ,"PYTHONPATH":cwd},capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("CareerOps public-only collector",result.stdout)
        for forbidden in ("--inbox","--request","--portal-uid","--negative-port"):
            self.assertNotIn(forbidden,result.stdout)
            self.assertNotIn(forbidden,command)
        with tempfile.TemporaryDirectory() as cwd:
            result=subprocess.run([*command[:5],"--public-ip","8.8.8.8","--inbox","/tmp/untrusted"],cwd=cwd,capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,2)

class PortalTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)
        os.chmod(self.path,0o700)
        self.cipher=TestCipher()
        if shutil.which("age") and shutil.which("age-keygen"):
            identity=self.path/"identity"
            subprocess.run(["age-keygen","-o",str(identity)],check=True,capture_output=True)
            identity.chmod(0o400)
            recipient=subprocess.check_output(["age-keygen","-y",str(identity)],text=True).strip()
            self.cipher=AgeCipher(recipient,identity)
        self.vault=ReviewVault(self.path,self.cipher)
        self.repo=ReadRepository()
        self.repo.document["version"]=3
        self.repo.state["quota_day"]="2026-12-26"
        self.inbox=Inbox()
        self.portal=ReviewPortal(lambda:repo_scope(self.repo),self.inbox,self.vault,clock=lambda:NOW)
    def tearDown(self):
        self.temp.cleanup()
    @unittest.skipUnless(importlib.util.find_spec("reportlab") and Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").is_file(),"PDF dependencies installed by J04 workflow")
    def test_browser_ten_real_pdfs_persist_after_restart(self):
        with build_portal_server(self.portal,PASSWORD,port=0) as server:
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            port=server.server_port
            origin=f"http://127.0.0.1:{port}"
            auth="Basic "+base64.b64encode(("operator:"+PASSWORD).encode()).decode()
            def call(method,path,fields=None,*,authenticated=True,same_origin=True,csrf=None):
                connection=http.client.HTTPConnection("127.0.0.1",port,timeout=20)
                headers={}
                if authenticated:headers["Authorization"]=auth
                body=None
                if fields is not None:
                    body=urlencode([("csrf",csrf or self.portal.csrf)]+fields)
                    headers.update({"Content-Type":"application/x-www-form-urlencoded","Origin":origin if same_origin else "https://example.invalid"})
                try:
                    connection.request(method,path,body,headers)
                    reply=connection.getresponse()
                    return reply.status,dict(reply.getheaders()),reply.read()
                finally:connection.close()
            try:
                self.assertEqual(call("GET","/dashboard",authenticated=False)[0],401)
                self.assertEqual(call("POST","/dashboard/collecte",[],same_origin=False)[0],403)
                self.assertEqual(call("POST","/dashboard/collecte",[],csrf="wrong")[0],403)
                self.assertEqual(call("POST","/dashboard/collecte",[])[0],303)
                self.assertTrue(self.inbox.requested)
                status,headers,raw=call("GET","/dashboard/offres")
                self.assertEqual(status,200)
                self.assertEqual(headers["Referrer-Policy"],"same-origin")
                page=raw.decode()
                self.assertIn("10 annonces",page)
                lot=re.search('name="lot" value="([a-f0-9]{64})"',page).group(1)
                self.assertEqual(call("POST","/dashboard/generer",[("lot",lot),("offer","wrong")])[1]["Location"],"/dashboard/offres?notice=blocked")
                self.assertEqual(call("POST","/dashboard/approuver",[("lot",lot)])[1]["Location"],"/dashboard/offres?notice=approved")
                page=call("GET","/dashboard/offres")[2].decode()
                ids=re.findall('name="offer" value="([a-f0-9]{64})"',page)
                self.assertEqual(len(ids),10)
                post=[("lot",lot)]+[("offer",i) for i in ids]
                status,headers,_=call("POST","/dashboard/generer",post)
                self.assertEqual((status,headers["Location"]),(303,"/dashboard/documents?notice=generated"))
                page=call("GET","/dashboard/documents")[2].decode()
                links=re.findall('href="(/dashboard/cv/[a-f0-9]{32})"',page)
                self.assertEqual(len(links),10)
                hashes=set()
                for link in links:
                    status,h,pdf=call("GET",link)
                    self.assertEqual(status,200)
                    self.assertEqual(h["Content-Type"],"application/pdf")
                    self.assertTrue(pdf.startswith(b"%PDF-"))
                    self.assertGreater(len(pdf),1000)
                    hashes.add(sha256(pdf).hexdigest())
                self.assertEqual(len(hashes),10)
                self.assertEqual(call("GET",links[0],authenticated=False)[0],401)
                identity=links[0].rsplit("/",1)[1]
                self.assertEqual(call("POST","/dashboard/valider",[("id",identity)])[1]["Location"],"/dashboard/documents?notice=validated")
                self.assertEqual(call("POST","/dashboard/generer",post)[1]["Location"],"/dashboard/offres?notice=selection")
                self.assertEqual(self.repo.state["simulated_today"],0)
                self.assertEqual(self.repo.state["applications_sent"],0)
            finally: server.shutdown();thread.join()
        reopened=ReviewVault(self.path,self.cipher)
        self.assertEqual(reopened.statistics("2026-12-26")["drafts"],10)
        self.assertEqual(reopened.statistics("2026-12-26")["approved"],1)
        self.assertEqual(reopened.statistics("2026-12-26")["sent"],0)
        self.assertEqual(reopened.available("2026-12-26"),0)
        self.assertTrue(reopened.get(identity)["pdf"].startswith(b"%PDF-"))
    def test_stop_and_stale_selection(self):
        lot,offers,_,_,_=self.portal.lot()
        self.portal.approve(lot)
        self.repo.state["emergency_stop"]=True
        with self.assertRaises(PermissionError):self.portal.generate(lot,[offer_key(offers[0])])
        self.repo.state["emergency_stop"]=False
        self.inbox.items["theodo"]=fixture("theodo",5)
        with self.assertRaises(PermissionError):self.portal.generate(lot,[offer_key(offers[0])])
        self.assertEqual(self.vault.statistics("2026-12-26")["drafts"],0)
    def test_invalid_source(self):
        item=fixture("scaleway")
        item["pages"][0]["sha256"]="0"*64
        with self.assertRaises(PermissionError):verify_source("scaleway",item,NOW)
    def test_expired_source(self):
        with self.assertRaises(PermissionError):verify_source("scaleway",fixture("scaleway"),NOW+timedelta(days=2))
    def test_wrong_filter(self):
        item=fixture("sfeir")
        item["pages"][0]["query"]=item["pages"][0]["query"].replace("team=Cloud","team=Other")
        with self.assertRaises(PermissionError):verify_source("sfeir",item,NOW)
    def test_scope_and_level(self):
        def offer(title,body="Entreprise créée il y a 15 ans. Linux."):
            return Offer("fixture","x","Fictive",title,"https://example.invalid/job",body,"Paris","CDI")
        for t in ("Talent Acquisition - Theodo Cloud","Project Manager - Cloud","Cloud Architect","Senior SRE","Ingénieur DevOps/cloud expérimenté"):
            self.assertTrue(occupational_check(offer(t)),t)
        self.assertFalse(occupational_check(offer("Site Reliability Engineer - Pôle Run")))
        self.assertTrue(occupational_check(offer("SRE","minimum 7 ans d'expérience")))
        self.assertTrue(occupational_check(offer("DevOps","7+ years of experience")))
        self.assertEqual(occupational_check(offer("Cloud Engineer GCP","3 ans minimum d’expérience en Cloud Engineering")), "Expérience minimale à vérifier")
        self.assertEqual(occupational_check(offer("Site Reliability Engineer","As a Senior Site Reliability Engineer, your mission is to operate cloud infrastructure.")), "Fonction ou niveau à vérifier")
        self.assertFalse(occupational_check(offer("SRE","15 ans de partenariat. You will work with a Senior Site Reliability Engineer.")))
        self.assertFalse(occupational_check(offer("Cloud Engineer","Une première expérience professionnelle en cloud.")))
    @unittest.skipUnless(shutil.which("age") and shutil.which("age-keygen"),"age needs to be installed in this runtime")
    def test_real_age_identity_and_ciphertext(self):
        identity=self.path/"second-identity"
        subprocess.run(["age-keygen","-o",str(identity)],check=True,capture_output=True)
        identity.chmod(0o400)
        recipient=subprocess.check_output(["age-keygen","-y",str(identity)],text=True).strip()
        cipher=AgeCipher(recipient,identity)
        raw=b"private fixture PDF"
        ciphertext=cipher.encrypt(raw)
        self.assertNotIn(raw,ciphertext)
        self.assertEqual(cipher.decrypt(ciphertext),raw)

if __name__=="__main__":unittest.main()
