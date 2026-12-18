"""Unit tests for local orchestration; browser integration lives in browser_tests."""
import unittest
from unittest.mock import patch
from careerops.portal_fallback_simulation import preview_with_fallback
from careerops.portal_simulation import PortalResult
from careerops.fallback_simulation import LocalTinyFishSimulator

A="00000000-0000-4000-8000-000000000001"
B="00000000-0000-4000-8000-000000000002"
OK=dict(simulation=True,emergency_stop=False,source_authorized=True)
TARGET="careerops.portal_fallback_simulation.run_fixture"

class BridgeTests(unittest.TestCase):
    def test_pre_launch_injection_and_budget(self):
        sim=LocalTinyFishSimulator(budget=1)
        with patch(TARGET) as browser:
            a=preview_with_fallback(sim,A,scenario="synthetic_pre_launch_failure",**OK)
            self.assertEqual(a.status,"SIMULATED_PREVIEW_ONLY")
            self.assertEqual(a,preview_with_fallback(sim,A,scenario="synthetic_pre_launch_failure",**OK))
            self.assertEqual(preview_with_fallback(sim,B,scenario="synthetic_pre_launch_failure",**OK).status,"ACTION_REQUIRED")
            browser.assert_not_called()
        self.assertEqual((sim.attempts,a.provider_calls,a.applications_sent),(1,0,0))

    def test_gates_and_unsupported_provider(self):
        sim=LocalTinyFishSimulator()
        with patch(TARGET) as browser:
            for field in OK:
                flags=dict(OK)
                flags[field]=not flags[field]
                self.assertEqual(preview_with_fallback(sim,A,**flags).status,"ACTION_REQUIRED")
            self.assertEqual(preview_with_fallback(sim,A,provider="unknown",**OK).status,"ACTION_REQUIRED")
            browser.assert_not_called()
        self.assertEqual(sim.attempts,0)

    def test_preview_and_no_retry_on_uncertainty(self):
        sim=LocalTinyFishSimulator()
        with patch(TARGET,return_value=PortalResult("PREVIEW_ONLY","human review required",("name","email","cv"))):
            self.assertEqual(preview_with_fallback(sim,A,**OK).status,"PREVIEW_ONLY")
        for result in (PortalResult("ACTION_REQUIRED","captcha"),
                       PortalResult("ACTION_REQUIRED","technical_pre_action_failure"),
                       PortalResult("PREVIEW_ONLY","human review required",("name",)),
                       PortalResult("PREVIEW_ONLY","human review required",("name","email","cv"),1)):
            with patch(TARGET,return_value=result):
                self.assertEqual(preview_with_fallback(sim,A,**OK).status,"ACTION_REQUIRED")
        with patch(TARGET,side_effect=RuntimeError("unexpected failure")):
            self.assertEqual(preview_with_fallback(sim,A,**OK).status,"ACTION_REQUIRED")
        self.assertEqual(sim.attempts,0)
