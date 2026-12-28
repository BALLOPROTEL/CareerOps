"""Offline qualification of the public SmartRecruiters path and independent admission."""
from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

from careerops import smartrecruiters_public as sr
from careerops.portal_feed import FeedInbox,encode
from careerops.review_policy import admit_operator_snapshot
from careerops.discovery import qualify
from careerops.review_portal import occupational_check
from test_review_portal import fixture as lever_fixture, NOW as LEVER_NOW

NOW=datetime(2026,12,28,19,0,tzinfo=timezone.utc)
STAMP="2026-12-28T18:59:55Z"
COMPANY="Inetum2"

def row(ident,name="Ingénieur DevOps",city="Rennes",company=COMPANY,contract="permanent",level="not_applicable"):
    return {"id":str(ident),"name":name,"company":{"identifier":company},"visibility":"PUBLIC",
            "location":{"country":"fr","city":city},"typeOfEmployment":{"id":contract},
            "experienceLevel":{"id":level},"refNumber":"REQ-"+str(ident)}

def detail(r):
    return {**r,"active":True,"postingUrl":"https://jobs.smartrecruiters.com/"+r["company"]["identifier"]+"/"+r["id"]+"-devops","jobAd":{"sections":{"jobDescription":{"text":"<p>Production Linux Docker, GitLab.</p>"},
                                           "qualifications":{"text":"Première expérience en informatique."}}}}

def page(rows,offset=0,total=None):
    return sr.encode({"offset":offset,"limit":sr.PAGE_LIMIT,"totalFound":len(rows) if total is None else total,"content":rows})

def collect(rows1=None,rows2=None,company=COMPANY):
    rows1=[row("1001",company=company)] if rows1 is None else rows1
    rows2=rows1 if rows2 is None else rows2
    routes={}
    for query,rows in zip(sr.QUERIES,(rows1,rows2)):
        for off in range(0,max(1,len(rows)),sr.PAGE_LIMIT):
            routes[sr.list_path(company,query,off)]=page(rows[off:off+sr.PAGE_LIMIT],off,len(rows))
    by_id={r["id"]:r for r in rows1+rows2}
    for r in sr.shortlist(company,rows1+rows2):
        routes[sr.detail_path(company,r[0])]=sr.encode(detail(by_id[r[0]]))
    with patch.object(sr,"fetch",side_effect=lambda path,*_:routes[path]) as fetch,patch.object(sr,"stamp",return_value=STAMP),patch.object(sr.time,"sleep"):
        result=sr.collect_company(company,"8.8.8.8",object())
        assert len(fetch.call_args_list)==len(routes)
        assert all(c.args[0] in routes for c in fetch.call_args_list)
    return result

class SmartRecruitersTests(unittest.TestCase):
    def test_collection_and_operator_admission(self):
        item=collect()
        (catalog,snapshot),loaded=sr.verify_source(COMPANY,item,NOW)
        self.assertEqual(loaded.source,"smartrecruiters:global:inetum2")
        offers=loaded.offers_at(NOW)
        self.assertEqual(len(offers),1)
        self.assertEqual(offers[0].url,"https://jobs.smartrecruiters.com/Inetum2/1001-devops")
        self.assertIn("Première expérience",offers[0].description)
        auth=sr.encode({"version":1,"source":loaded.source,"catalog_sha256":sr.digest(catalog),
                        "snapshot_sha256":sr.digest(snapshot),"approved":True,"egress_qualified":True,
                        "approved_at":NOW.strftime("%Y-%m-%dT%H:%M:%SZ")})
        self.assertEqual(admit_operator_snapshot(catalog,snapshot,auth,now=NOW).offers_at(NOW),offers)
    def test_production_exploitation_role_is_not_lost(self):
        item=collect([row(1001,"Ingénieur d’exploitation informatique")],[])
        _,loaded=sr.verify_source(COMPANY,item,NOW)
        offer=loaded.offers_at(NOW)[0]
        self.assertEqual(occupational_check(offer),"")
        self.assertEqual(qualify(offer,{"skills":["Linux","Docker","GitLab"]}).decision,"priority")
    def test_multi_page_dedup_selection_and_cap(self):
        rows=[row(i,city="Paris") for i in range(51)]
        rows += [row(100,"Ingénieur exploitation","Rennes"),row(101,"DevOps Senior"),
                 row(102,"Ingénieur DevOps",level="mid_senior_level"),
                 row(103,"DevOps",contract="intern")]
        item=collect(rows,[rows[0],rows[-4]])
        self.assertEqual(len(item["pages"]),3)
        self.assertEqual(len(item["details"]),12)
        _,loaded=sr.verify_source(COMPANY,item,NOW)
        ids=[x.external_id for x in loaded.offers_at(NOW)]
        self.assertIn("100",ids)
        for rejected in ("101","102","103"):self.assertNotIn(rejected,ids)
    def test_empty_source_is_valid(self):
        item=collect([],[])
        self.assertEqual(sr.verify_source(COMPANY,item,NOW)[1].offers_at(NOW),())
    def test_no_incomplete_or_tampered_receipts(self):
        mutations=(lambda x:x["pages"].pop(),lambda x:x["details"].pop(),
                   lambda x:x["pages"][0].update(sha256="0"*64),
                   lambda x:x["proof"].update(negative_control=False),
                   lambda x:x["pages"][0].update(path="/v1/companies/Other/postings"),
                   lambda x:x.update(count=9))
        for mutate in mutations:
            item=collect();mutate(item)
            with self.assertRaises((ValueError,PermissionError)):sr.verify_source(COMPANY,item,NOW)
    def test_expired_evidence(self):
        with self.assertRaises(ValueError):sr.verify_source(COMPANY,collect(),NOW+timedelta(days=2))
    def test_scope_and_detail_rejections(self):
        valid=row(1001)
        for key,value in (("visibility","INTERNAL"),("company",{"identifier":"Other"}),
                          ("location",{"country":"us","city":"New York"}),("company",None)):
            changed={**valid,key:value}
            with self.assertRaises(ValueError):sr.parse_page(COMPANY,page([changed]),0)
        expected=sr.identity_fields(COMPANY,valid)
        for changed in ({**detail(valid),"active":False},{**detail(valid),"name":"Different role"},
                        {**detail(valid),"jobAd":{}},{**detail(valid),"postingUrl":"https://example.invalid/job"},{"id":"1001"}):
            with self.assertRaises(ValueError):sr.parse_detail(COMPANY,sr.encode(changed),expected)
        for ip in ("127.0.0.1","10.0.0.1","::1","224.0.0.1"):
            with self.assertRaises(ValueError):sr.public_ipv4(ip)
    def test_malformed_paging_or_duplicate(self):
        r=row(1)
        with self.assertRaises(ValueError):sr.parse_page(COMPANY,page([r],0,2),0)
        with self.assertRaises(ValueError):sr.parse_page(COMPANY,page([r,r]),0)
        rows=[row(i) for i in range(50)]
        responses=[page(rows,0,51),page([rows[0]],50,51)]
        with patch.object(sr,"fetch",side_effect=responses),patch.object(sr,"stamp",return_value=STAMP),patch.object(sr.time,"sleep"):
            with self.assertRaisesRegex(ValueError,"duplicate in search"):sr.collect_company(COMPANY,"8.8.8.8",object())
    def test_feed_inbox_independent_and_optional(self):
        # The old source is collected/verified independently; absence or failure
        # of the new source cannot remove the prior successful lot.
        inbox=FeedInbox("/feeds/latest.json","/requests",10003)
        lever=encode({"sources":{"theodo":lever_fixture("theodo",1)},"errors":{},"request":"a"*32})
        smart=encode({"sources":{COMPANY:collect()},"errors":{},"request":"b"*32})
        with patch("careerops.portal_feed._read",side_effect=[FileNotFoundError(),smart]):
            inputs,snapshots,errors=inbox.read(NOW)
        self.assertEqual(set(inputs),{COMPANY})
        self.assertEqual(len(snapshots[COMPANY].offers_at(NOW)),1)
        with patch("careerops.portal_feed._read",side_effect=[lever,FileNotFoundError()]):
            inputs,snapshots,errors=inbox.read(LEVER_NOW)
        self.assertEqual(set(inputs),{"theodo"})
        with patch("careerops.portal_feed._read",side_effect=[lever,b"invalid"]):
            inputs,snapshots,errors=inbox.read(LEVER_NOW)
        self.assertEqual(set(inputs),{"theodo"})
        self.assertIn("smartrecruiters",errors)
    def test_unit_isolated_and_fixed(self):
        path=Path(__file__).resolve().parents[1]/"scripts/render-smartrecruiters-collector-unit.py"
        spec=importlib.util.spec_from_file_location("smart_unit",path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        unit=module.render("8.8.8.8",10003)
        for token in ("IPAddressDeny=any","IPAddressAllow=8.8.8.8/32","User=10003","RestrictAddressFamilies=AF_INET",
                      "ProtectSystem=strict","ReadWritePaths=/var/lib/careerops-review/feeds",
                      "/var/lib/careerops-review/archive-identity.key","careerops.smartrecruiters_worker"):
            self.assertIn(token,unit)
        for invalid in ("127.0.0.1","192.168.1.1"):
            with self.assertRaises(ValueError):module.render(invalid,10003)
        with self.assertRaises(ValueError):module.render("8.8.8.8",10002)

if __name__=="__main__":unittest.main()
