"""Pure tests for the two-image qualification harness; no Docker required."""
import unittest
from types import SimpleNamespace
from scripts.ci_joint_bridge_fixture import (
    CROSS_ROLE_PROBE, STATUS_PROBE, cross_role_denials, joint_scenarios, manifest_entries,
)


def require(ok, label):
    if not ok:
        raise ValueError(label)


class JointBridgeFixtureTests(unittest.TestCase):
    def test_manifest_exact_members(self):
        lines = ["a" * 64 + "  image.tar", "b" * 64 + "  image.id"]
        self.assertEqual(manifest_entries(lines, {"image.tar", "image.id"}, require),
                         {"image.tar": "a" * 64, "image.id": "b" * 64})

    def test_manifest_rejects_duplicate_unexpected_and_traversal(self):
        for names in (["image.tar", "image.tar"], ["image.tar", "../image.id"],
                      ["image.tar", "/image.id"], ["image.tar", "unexpected"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                manifest_entries(["a" * 64 + "  " + name for name in names],
                                 {"image.tar", "image.id"}, require)

    def test_joint_matrix_and_final_stop(self):
        state = {}
        control_calls, status_calls, review_calls = [], [], []
        def controls(stop, limit):
            control_calls.append((stop, limit))
            state.update(mode="simulation", emergency_stop=stop, daily_limit=limit,
                         quota_day="2026-12-21", simulated_today=1, applications_sent=0)
        def status_call(ca, token, code, body):
            status_calls.append((ca, token, code, body))
        def review_call(token, code, body):
            review_calls.append((token, code, body))
        joint_scenarios(require, controls, lambda: dict(state), lambda: "unchanged",
                        status_call, review_call, "synthetic-bridge", "synthetic-review",
                        "bridge-ca", "review-ca", {"result": "REVIEW_ONLY"})
        self.assertEqual(control_calls, [(True, 2), (False, 2), (False, 1), (True, 1)])
        self.assertEqual([x[2] for x in status_calls], [200, 401, None, 200, 200, 200])
        self.assertEqual([x[1] for x in review_calls], [409, 401, 200, 409, 409])
        self.assertEqual(status_calls[1][:3], ("bridge-ca", "synthetic-review", 401))
        self.assertEqual(status_calls[2][:3], ("review-ca", "synthetic-bridge", None))
        self.assertEqual(review_calls[1][:2], ("synthetic-bridge", 401))
        self.assertIs(state["emergency_stop"], True)
        self.assertEqual(state["daily_limit"], 1)

    def test_joint_rejects_mutation_and_wrong_state(self):
        probes = iter(["initial", "changed"])
        state = dict(mode="simulation", emergency_stop=True, daily_limit=2,
                     quota_day="2026-12-21", simulated_today=1, applications_sent=0)
        args = (require, lambda *_: None, lambda: state, lambda: next(probes),
                lambda *_: None, lambda *_: None, "synthetic-bridge", "synthetic-review",
                "bridge-ca", "review-ca", {"result": "REVIEW_ONLY"})
        with self.assertRaisesRegex(ValueError, "modified business"):
            joint_scenarios(*args)
        state["applications_sent"] = 1
        probes = iter(["initial"])
        with self.assertRaisesRegex(ValueError, "Unexpected synthetic joint state"):
            joint_scenarios(*args)

    def test_shared_http_credential_rejected_before_controls(self):
        with self.assertRaisesRegex(ValueError, "Shared HTTP credential"):
            joint_scenarios(require, lambda *_: self.fail("Controls changed"), lambda: {},
                            lambda: None, lambda *_: None, lambda *_: None,
                            "same-synthetic", "same-synthetic", "ca1", "ca2", {})

    def test_cross_role_denial_must_prove_specific_marker(self):
        calls = []
        def docker(label, *args, **kwargs):
            calls.append((args, kwargs))
            return SimpleNamespace(returncode=0, stdout="PASS_CROSS_ROLE_HBA\n", stderr="")
        cross_role_denials(docker, require, "review", "bridge", "review-secret", "bridge-secret")
        self.assertEqual([x[0][2] for x in calls], ["review", "bridge"])
        self.assertEqual([x[1]["data"] for x in calls], ["bridge-secret", "review-secret"])
        with self.assertRaisesRegex(ValueError, "denial not proven"):
            cross_role_denials(lambda *_a, **_kw: SimpleNamespace(returncode=1, stdout=""),
                               require, "review", "bridge", "review-secret", "bridge-secret")

    def test_embedded_probes_compile(self):
        compile(STATUS_PROBE.read_text(), "status-test", "exec")
        compile(CROSS_ROLE_PROBE.read_text(), "hba-test", "exec")


if __name__ == "__main__":
    unittest.main()
