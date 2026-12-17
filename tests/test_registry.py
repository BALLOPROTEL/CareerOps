from dataclasses import replace
from datetime import date,timedelta
from pathlib import Path
import tempfile
import json
import unittest
from careerops.registry import load_catalog, authorized_boards

CATALOG=Path(__file__).resolve().parents[1]/"config"/"sources.json"

class RegistryTests(unittest.TestCase):
    def test_checked_in_sources_disabled(self):
        sources=load_catalog(CATALOG)
        self.assertEqual(len(sources),2)
        self.assertFalse(any(s.enabled for s in sources))
        self.assertEqual(authorized_boards(sources,operator_approved=tuple(s.board for s in sources),egress_qualified=True,today=date(2026,12,17)),())
    def test_explicit_approval_and_freshness(self):
        s=replace(load_catalog(CATALOG)[0],enabled=True)
        args={"operator_approved":(s.board,),"egress_qualified":True,"today":s.verified_on}
        self.assertEqual(authorized_boards([s],**args),(s.board,))
        self.assertEqual(authorized_boards([s],**dict(args,egress_qualified=False)),())
        self.assertEqual(authorized_boards([s],**dict(args,operator_approved=())),())
        self.assertEqual(authorized_boards([s],**dict(args,today=s.verified_on+timedelta(days=31))),())
    def test_mismatched_host_or_slug_rejected(self):
        raw=json.loads(CATALOG.read_text())
        for url in ("https://job-boards.greenhouse.io/other","https://evil.example/dataiku"):
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/"catalog.json"
                altered=json.loads(json.dumps(raw))
                altered["sources"][0]["board_url"]=url
                p.write_text(json.dumps(altered))
                with self.assertRaises(ValueError): load_catalog(p)
