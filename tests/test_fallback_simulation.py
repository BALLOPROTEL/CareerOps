import unittest
from careerops.fallback_simulation import LocalTinyFishSimulator,PrimaryOutcome

A="00000000-0000-4000-8000-000000000001"
B="00000000-0000-4000-8000-000000000002"
OK=dict(simulation=True,emergency_stop=False,source_authorized=True,pre_action_proven=True)

class FallbackTests(unittest.TestCase):
    def test_only_technical_pre_action(self):
        sim=LocalTinyFishSimulator()
        for outcome in PrimaryOutcome:
            if outcome in {PrimaryOutcome.PREVIEW_ONLY,PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE}: continue
            with self.subTest(outcome=outcome):
                self.assertEqual(sim.evaluate(A,outcome,**OK).status,"ACTION_REQUIRED")
        self.assertEqual(sim.attempts,0)
        self.assertEqual(sim.evaluate(A,PrimaryOutcome.PREVIEW_ONLY,**OK).status,"PREVIEW_ONLY")
    def test_idempotency_budget_and_zero_provider_calls(self):
        sim=LocalTinyFishSimulator(budget=1)
        result=sim.evaluate(A,PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE,**OK)
        self.assertEqual(result.status,"SIMULATED_PREVIEW_ONLY")
        self.assertTrue(result.simulation_reference.startswith("SIM-TINYFISH-"))
        self.assertEqual(result.provider_calls,0)
        self.assertEqual(result.applications_sent,0)
        self.assertEqual(sim.evaluate(A,PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE,**OK),result)
        self.assertEqual(sim.evaluate(B,PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE,**OK).status,"ACTION_REQUIRED")
        self.assertEqual(sim.attempts,1)
    def test_fail_closed_controls(self):
        sim=LocalTinyFishSimulator()
        for field in OK:
            flags=dict(OK)
            flags[field]=not flags[field]
            self.assertEqual(sim.evaluate(A,PrimaryOutcome.TECHNICAL_PRE_ACTION_FAILURE,**flags).status,"ACTION_REQUIRED")
        self.assertEqual(sim.evaluate(A,"technical_pre_action_failure",**OK).status,"ACTION_REQUIRED")
        self.assertEqual(sim.attempts,0)
