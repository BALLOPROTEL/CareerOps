import unittest

from careerops.domain import Evidence, SendPolicy, State, offer_key, transition


class DomainTests(unittest.TestCase):
    def test_default_dry_run(self):
        self.assertFalse(SendPolicy().permits(reserved_today=0, state=State.PREPARED))

    def test_live_requires_all_controls(self):
        for policy in (
            SendPolicy(live_mode=True, consent=True),
            SendPolicy(live_mode=True, channel_allowed=True),
            SendPolicy(live_mode=True, consent=True, channel_allowed=True, emergency_stop=True),
        ):
            self.assertFalse(policy.permits(reserved_today=0, state=State.PREPARED))

    def test_quota_and_state(self):
        p = SendPolicy(live_mode=True, consent=True, channel_allowed=True)
        self.assertTrue(p.permits(reserved_today=9, state=State.PREPARED))
        self.assertFalse(p.permits(reserved_today=10, state=State.PREPARED))
        self.assertFalse(p.permits(reserved_today=-1, state=State.PREPARED))
        self.assertFalse(p.permits(reserved_today=0, state=State.UNCERTAIN))

    def test_sent_requires_proof(self):
        for evidence in (None, Evidence.RECRUITER_ACK, Evidence.DELIVERY_FAILURE):
            with self.assertRaises(ValueError):
                transition(State.RESERVED, State.SENT, evidence)
        self.assertEqual(transition(State.RESERVED, State.SENT, Evidence.SEND_ACCEPTED), State.SENT)

    def test_recruiter_receipt_is_distinct(self):
        with self.assertRaises(ValueError):
            transition(State.SENT, State.RECEIVED, Evidence.SEND_ACCEPTED)
        self.assertEqual(transition(State.SENT, State.RECEIVED, Evidence.RECRUITER_ACK), State.RECEIVED)

    def test_bounce_and_uncertain(self):
        self.assertEqual(transition(State.SENT, State.BOUNCED, Evidence.DELIVERY_FAILURE), State.BOUNCED)
        with self.assertRaises(ValueError):
            transition(State.UNCERTAIN, State.RESERVED)
        with self.assertRaises(ValueError):
            transition(State.BOUNCED, State.PREPARED)

    def test_dedup_and_isolation(self):
        k = offer_key("tenant-a", " Fictional Co ", "Engineer", "REF-1")
        self.assertEqual(k, offer_key("tenant-a", "fictional co", "Other title", "ref-1"))
        self.assertNotEqual(k, offer_key("tenant-b", "fictional co", "Engineer", "ref-1"))
        self.assertNotEqual(k, offer_key("tenant-a", "fictional co", "Engineer", "ref-2"))
        self.assertEqual(offer_key("a", "Acme", " DevOps  Junior "), offer_key("a", "acme", "devops junior"))
        with self.assertRaises(ValueError):
            offer_key("", "Acme", "DevOps")


if __name__ == "__main__":
    unittest.main()
