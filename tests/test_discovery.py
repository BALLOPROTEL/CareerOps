import unittest
from careerops.discovery import Board, parse_feed, qualify, rank

PROFILE={"target_roles":["DevOps"],"skills":["Linux","Git","CI/CD"],"availability":"2027-09-01"}
G=Board("greenhouse","fictional","Fictional Co",("boards.greenhouse.io",))
L=Board("lever","fictional","Fictional Co",("jobs.eu.lever.co",),"eu")
ROW={"id":123,"title":"Junior DevOps Engineer","absolute_url":"https://boards.greenhouse.io/fictional/jobs/123","location":{"name":"Paris, France"},"content":"&lt;p&gt;Linux Git CI/CD. Start immediately.&lt;/p&gt;","requisition_id":"REQ-123"}
class DiscoveryTests(unittest.TestCase):
    def test_greenhouse(self):
        o=parse_feed(G,{"jobs":[ROW]})[0]
        self.assertEqual(o.reference,"REQ-123")
        self.assertEqual(o.description,"Linux Git CI/CD. Start immediately.")
        self.assertEqual(qualify(o,PROFILE).decision,"priority")
        self.assertIn("availability_not_a_filter",qualify(o,PROFILE).reasons)
        self.assertEqual(qualify(o,PROFILE).matched_skills,("CI/CD","Git","Linux"))
    def test_lever_eu(self):
        o=parse_feed(L,[{"id":"abc","text":"Cloud Engineer","hostedUrl":"https://jobs.eu.lever.co/fictional/abc","categories":{"location":"Nantes","commitment":"Full-time"},"descriptionPlain":"Linux"}])[0]
        self.assertEqual(o.reference,"")
        self.assertEqual(L.feed_url,"https://api.eu.lever.co/v0/postings/fictional?mode=json")
        self.assertEqual(o.location,"Nantes")
    def test_untrusted_and_duplicate(self):
        for url in ("http://boards.greenhouse.io/a","https://boards.greenhouse.io.evil.example/a","https://user@boards.greenhouse.io/a","https://boards.greenhouse.io:444/a"):
            with self.assertRaises(ValueError): parse_feed(G,{"jobs":[dict(ROW,absolute_url=url)]})
        with self.assertRaises(ValueError): parse_feed(G,{"jobs":[ROW,ROW]})
        with self.assertRaises(ValueError): Board("greenhouse","../x","Fake",("boards.greenhouse.io",))
    def test_ranking_and_review(self):
        offers=parse_feed(G,{"jobs":[dict(ROW,id=1,title="Senior DevOps Lead"),dict(ROW,id=2,title="Junior DevOps Engineer")]})
        self.assertEqual(rank(offers,PROFILE)[0][0].external_id,"2")
        self.assertEqual(qualify(offers[0],PROFILE).decision,"review")
        self.assertEqual(qualify(parse_feed(G,{"jobs":[dict(ROW,location={"name":"Unknown"})]})[0],PROFILE).decision,"review")
    def test_html_script_is_not_skill(self):
        o=parse_feed(G,{"jobs":[dict(ROW,content="<script>Linux</script><p>GitHub</p>")]})[0]
        self.assertEqual(qualify(o,PROFILE).matched_skills,())
