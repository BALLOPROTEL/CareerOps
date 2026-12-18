import unittest
from careerops.dashboard_snapshot import read_dashboard

BASE={"mode":"simulation","emergency_stop":True,"daily_limit":10,
      "quota_day":"2027-01-01","simulated_today":0,"applications_sent":0}

class FixtureRepository:
    def __init__(self,status): self.status=status; self.reads=0
    def simulation_status(self): self.reads+=1; return self.status

class DashboardTests(unittest.TestCase):
    def test_stopped_readonly_and_unmeasured(self):
        repo=FixtureRepository(dict(BASE))
        s=read_dashboard(repo)
        self.assertEqual(repo.reads,1)
        self.assertTrue(s.emergency_stop)
        self.assertFalse(s.simulation_reservations_allowed)
        self.assertEqual(s.remaining_simulation_quota,10)
        self.assertEqual(s.applications_sent_by_careerops,0)
        self.assertIn("EMERGENCY_STOP_ACTIVE",s.alerts)
        for k in ("automation_rate","submission_rate","recruiter_response_rate","provider_cost"):
            self.assertIsNone(s.as_dict()[k])
        self.assertEqual(repo.status,BASE)
    def test_quota_and_reservations_not_sends(self):
        for reserved,remaining in ((3,7),(10,0),(12,0)):
            with self.subTest(reserved=reserved):
                s=read_dashboard(FixtureRepository(dict(BASE,emergency_stop=False,simulated_today=reserved)))
                self.assertEqual(s.remaining_simulation_quota,remaining)
                self.assertEqual(s.reservations_simulated_today,reserved)
                self.assertEqual(s.applications_sent_by_careerops,0)
                self.assertEqual(s.simulation_reservations_allowed,remaining>0)
                self.assertEqual(s.timezone,"Europe/Paris")
        self.assertIn("SIMULATION_QUOTA_ABOVE_CURRENT_LIMIT",s.alerts)
    def test_invalid_status_rejected(self):
        for patch in ({"mode":"live"},{"emergency_stop":1},{"daily_limit":True},
                      {"daily_limit":11},{"simulated_today":-1},{"simulated_today":False},
                      {"applications_sent":1},{"applications_sent":False},
                      {"quota_day":"2027-1-1"},{"unknown":1}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                read_dashboard(FixtureRepository(dict(BASE,**patch)))
        incomplete=dict(BASE); del incomplete["quota_day"]
        with self.assertRaises(ValueError): read_dashboard(FixtureRepository(incomplete))
