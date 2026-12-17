import json
import unittest
from unittest.mock import MagicMock
from careerops.persistence import Repository, profile_payload


class PersistenceTests(unittest.TestCase):
    def setUp(self):
        self.conn = MagicMock()
        self.cursor = self.conn.cursor.return_value.__enter__.return_value
        self.cursor.fetchone.return_value = (1,)
        self.repo = Repository(self.conn, "00000000-0000-4000-8000-000000000001")

    def test_profile(self):
        payload = {"target_roles":["DevOps"],"skills":["Linux"],"availability":"2027-09-01"}
        self.assertEqual(json.loads(profile_payload(payload)),payload)
        for invalid in ({}, dict(payload,availability="2027-02-30"),dict(payload,skills=[]),dict(payload,password="secret")):
            with self.assertRaises((ValueError,TypeError)):
                profile_payload(invalid)

    def test_parameterized_ingestion(self):
        self.repo.ingest_offer(" Fictional Co ", " DevOps  Junior ", "REF-1","fixture","1")
        statement,params=self.cursor.execute.call_args.args
        self.assertNotIn("fictional co",statement)
        self.assertEqual(params[2:5],("fictional co","devops junior","ref-1"))

    def test_simulation_only(self):
        self.repo.reserve_simulation(1,"00000000-0000-4000-8000-000000000002")
        self.assertIn("reserve_simulation",self.cursor.execute.call_args.args[0])
        self.assertFalse(hasattr(self.repo,"send"))
        self.conn.commit.assert_not_called()
