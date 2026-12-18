import unittest
from careerops.portal_simulation import run_fixture

class PortalTests(unittest.TestCase):
    def test_preview(self):
        r=run_fixture(simulation=True,emergency_stop=False)
        self.assertEqual(r.status,"PREVIEW_ONLY")
        self.assertEqual(r.filled_fields,("name","email","cv"))
        self.assertEqual(r.applications_sent,0)
    def test_blockers(self):
        for scenario in ("captcha","mfa","unknown","network"):
            with self.subTest(scenario=scenario):
                r=run_fixture(scenario=scenario,simulation=True,emergency_stop=False)
                self.assertEqual(r.status,"ACTION_REQUIRED")
                self.assertEqual(r.filled_fields,())
                self.assertEqual(r.applications_sent,0)
    def test_stop_default(self):
        self.assertEqual(run_fixture().status,"ACTION_REQUIRED")
        self.assertEqual(run_fixture(simulation=True).status,"ACTION_REQUIRED")

    def test_synthetic_provider_variants(self):
        for provider in ("greenhouse","lever"):
            with self.subTest(provider=provider):
                self.assertEqual(run_fixture(provider=provider,simulation=True,emergency_stop=False).status,"PREVIEW_ONLY")
        self.assertEqual(run_fixture(provider="unknown",simulation=True,emergency_stop=False).status,"ACTION_REQUIRED")
    def test_no_automatic_consent_or_unknown_answers(self):
        for scenario in ("consent","hidden","disabled","select"):
            with self.subTest(scenario=scenario):
                r=run_fixture(scenario=scenario,simulation=True,emergency_stop=False)
                self.assertEqual(r.status,"ACTION_REQUIRED")
                self.assertEqual(r.filled_fields,())
                self.assertEqual(r.applications_sent,0)

    def test_strict_field_preflight(self):
        for provider in ("generic","greenhouse","lever"):
            for scenario in ("duplicate","wrong_type","readonly"):
                with self.subTest(provider=provider,scenario=scenario):
                    result=run_fixture(provider=provider,scenario=scenario,simulation=True,emergency_stop=False)
                    self.assertEqual(result.status,"ACTION_REQUIRED")
                    self.assertEqual(result.filled_fields,())
                    self.assertEqual(result.applications_sent,0)
