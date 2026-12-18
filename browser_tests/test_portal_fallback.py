"""Actual local Chromium integration; no real portals or credentials."""
import unittest
from careerops.portal_fallback_simulation import preview_with_fallback
from careerops.fallback_simulation import LocalTinyFishSimulator

A="00000000-0000-4000-8000-000000000001"
OK=dict(simulation=True,emergency_stop=False,source_authorized=True)

class BrowserFallbackTests(unittest.TestCase):
    def test_browser_preview_and_protected_failures(self):
        sim=LocalTinyFishSimulator()
        for provider in ("generic","greenhouse","lever"):
            with self.subTest(provider=provider):
                r=preview_with_fallback(sim,A,provider=provider,**OK)
                self.assertEqual(r.status,"PREVIEW_ONLY")
                self.assertEqual((r.applications_sent,r.provider_calls),(0,0))
        for scenario in ("captcha","mfa","unknown","network","consent","hidden","disabled","select","duplicate","wrong_type","readonly"):
            with self.subTest(scenario=scenario):
                r=preview_with_fallback(sim,A,scenario=scenario,**OK)
                self.assertEqual(r.status,"ACTION_REQUIRED")
                self.assertEqual((r.applications_sent,r.provider_calls),(0,0))
        self.assertEqual(sim.attempts,0)
        r=preview_with_fallback(sim,A,scenario="synthetic_pre_launch_failure",**OK)
        self.assertEqual(r.status,"SIMULATED_PREVIEW_ONLY")
        self.assertEqual((sim.attempts,r.applications_sent,r.provider_calls),(1,0,0))
        self.assertEqual(r,preview_with_fallback(sim,A,scenario="synthetic_pre_launch_failure",**OK))
        print("PASS: actual offline browser previews, protected failures blocked, synthetic fallback only, zero sends/provider calls",flush=True)
