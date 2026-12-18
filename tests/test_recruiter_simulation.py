from dataclasses import replace
import unittest
from careerops.domain import State, Evidence
from careerops.recruiter_simulation import ApplicationFixture, RecruiterEvent, Intent, LocalRecruiterReconciler

OK=dict(simulation=True,emergency_stop=False,source_authorized=True)
APP=ApplicationFixture("tenant-a","app-a","account-a","thread-a",State.SENT,False,"2027-09-01")
ACK=RecruiterEvent("tenant-a","app-a","account-a","thread-a","message-a",Intent.ACKNOWLEDGEMENT,Evidence.RECRUITER_ACK,True)

class RecruiterTests(unittest.TestCase):
    def test_exact_match_and_evidence(self):
        ledger=LocalRecruiterReconciler([APP])
        for event in (replace(ACK,tenant="tenant-b"),replace(ACK,application="app-b"),
                      replace(ACK,account="account-b"),replace(ACK,thread="thread-b"),
                      replace(ACK,verified=False),replace(ACK,evidence=None)):
            self.assertEqual(ledger.evaluate(event,**OK).status,"ACTION_REQUIRED")
        self.assertEqual(ledger.state("tenant-a","app-a"),State.SENT)
        result=ledger.evaluate(ACK,**OK)
        self.assertEqual(result.status,"SIMULATED_RECONCILED")
        self.assertEqual(result.fixture_state,State.RECEIVED)
        self.assertEqual(result.messages_sent,0)
        self.assertEqual(ledger.evaluate(ACK,**OK).status,"DUPLICATE_IGNORED")
        conflict=replace(ACK,intent=Intent.REJECTION,evidence=Evidence.RECRUITER_REJECTION)
        self.assertEqual(ledger.evaluate(conflict,**OK).status,"ACTION_REQUIRED")
        self.assertEqual(ledger.state("tenant-a","app-a"),State.RECEIVED)

    def test_stop_and_unsent_simulation(self):
        ledger=LocalRecruiterReconciler([APP])
        for field in OK:
            flags=dict(OK);flags[field]=not flags[field]
            self.assertEqual(ledger.evaluate(ACK,**flags).status,"ACTION_REQUIRED")
        self.assertEqual(ledger.state("tenant-a","app-a"),State.SENT)
        unsent=LocalRecruiterReconciler([replace(APP,state=State.PREPARED,simulated_not_sent=True)])
        self.assertEqual(unsent.evaluate(ACK,**OK).status,"ACTION_REQUIRED")
        self.assertEqual(unsent.state("tenant-a","app-a"),State.PREPARED)

    def test_sensitive_requests_and_availability(self):
        ledger=LocalRecruiterReconciler([APP])
        for intent in (Intent.SALARY,Intent.INTERVIEW,Intent.DOCUMENTS,Intent.COMMITMENT,Intent.UNKNOWN):
            event=replace(ACK,message=intent.value,intent=intent,evidence=None)
            result=ledger.evaluate(event,**OK)
            self.assertEqual(result.status,"ACTION_REQUIRED")
            self.assertIsNone(result.draft)
            self.assertEqual(result.messages_sent,0)
        event=replace(ACK,message="availability",intent=Intent.AVAILABILITY,evidence=None)
        result=ledger.evaluate(event,**OK)
        self.assertEqual(result.status,"DRAFT_REVIEW")
        self.assertIn("1 septembre 2027",result.draft)
        self.assertTrue(result.requires_review)
        self.assertEqual(result.messages_sent,0)
        self.assertIsNone(ledger.evaluate(event,**OK).draft)
        self.assertEqual(LocalRecruiterReconciler([replace(APP,approved_availability=None)]).evaluate(event,**OK).status,"ACTION_REQUIRED")

    def test_rejection_bounce_and_ambiguous_threads(self):
        with self.assertRaises(ValueError):
            LocalRecruiterReconciler([APP,replace(APP,application="app-b")])
        for intent,evidence,target in ((Intent.REJECTION,Evidence.RECRUITER_REJECTION,State.REJECTED),
                                       (Intent.DELIVERY_FAILURE,Evidence.DELIVERY_FAILURE,State.BOUNCED)):
            ledger=LocalRecruiterReconciler([APP])
            result=ledger.evaluate(replace(ACK,intent=intent,evidence=evidence),**OK)
            self.assertEqual(result.fixture_state,target)
            self.assertEqual(ledger.evaluate(replace(ACK,message="later"),**OK).status,"ACTION_REQUIRED")
        ledger=LocalRecruiterReconciler([replace(APP,state=State.UNCERTAIN)])
        self.assertEqual(ledger.evaluate(ACK,**OK).fixture_state,State.RECEIVED)
