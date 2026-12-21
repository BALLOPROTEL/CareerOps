"""Pure tests for the CI-only native two-credential orchestration."""
import copy
import json
import secrets
import shutil
import subprocess
import unittest
from types import SimpleNamespace

from scripts.ci_joint_n8n_fixture import (
    BLOCKED, DENIED, EXPORT_JS, GATE, INVALID, REVIEWED, STATUS_ID, exact_response,
    joint_workflow, native_joint_scenarios, scenario_plan, verify_joint_execution,
)
from scripts.ci_review_n8n_fixture import CREDENTIAL_ID, INACTIVE_EXPORT_JS, MARKERS


def require(ok, label):
    if not ok:
        raise ValueError(label)


def status(stop=False, limit=2):
    return {"mode": "simulation", "quota_day": "2026-12-21", "emergency_stop": stop,
            "daily_limit": limit, "simulated_today": 1, "applications_sent": 0}


class JointN8nFixtureTests(unittest.TestCase):
    def test_graph_is_status_then_gate_then_review(self):
        fixture = joint_workflow("allowed", 200, status(), 200, {"result": "REVIEW_ONLY"})
        self.assertIs(fixture["active"], False)
        requests = [item for item in fixture["nodes"] if item["type"] == "n8n-nodes-base.httpRequest"]
        self.assertEqual([(n["parameters"]["method"], n["credentials"]["httpHeaderAuth"]["id"])
                          for n in requests], [("GET", STATUS_ID), ("POST", CREDENTIAL_ID)])
        self.assertEqual([n["parameters"]["url"] for n in requests],
                         ["https://careerops-n8n-bridge.internal:8443/v1/simulation-status",
                          "https://careerops-review.internal:8444/v1/review-batch"])
        for request in requests:
            self.assertFalse(request["parameters"]["options"]["redirect"]["redirect"]["followRedirects"])
            self.assertNotIn("headerParameters", request["parameters"])
            self.assertNotIn("bodyParameters", request["parameters"])
        gate = fixture["connections"]["Gate permits review"]["main"]
        self.assertEqual(gate[0][0]["node"], "Review HTTPS")
        self.assertEqual(gate[1][0]["node"], "Gate blocked")
        self.assertEqual(fixture["connections"]["Exact status"]["main"][1][0]["node"], "Unexpected response")
        self.assertIn("$json.body.emergency_stop === false", GATE)
        self.assertIn("$json.body.simulated_today < $json.body.daily_limit", GATE)
        self.assertIn("$json.body.applications_sent === 0", GATE)

    def test_exact_response_rejects_nonprimitive_and_unknown_key(self):
        for body in ({"invalid-key": 1}, {"known": []}, {"known": None}):
            with self.subTest(body=body), self.assertRaises(ValueError):
                exact_response(200, body)
        self.assertIn('statusCode === 200', exact_response(200, {"ok": True}))
        self.assertIn('body.ok === true', exact_response(200, {"ok": True}))

    def test_invalid_case_refused(self):
        with self.assertRaises(ValueError):
            joint_workflow("foreign", 200, status(), 200, {})

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for export predicate")
    def test_export_proof_rejects_tampering(self):
        fixture = joint_workflow("allowed", 200, status(), 200, {"result": "REVIEW_ONLY"})
        input_values = [{"id": key, "type": "httpHeaderAuth",
                         "data": {"name": "Authorization", "value": "Bearer " + secrets.token_urlsafe(32)}}
                        for key in (STATUS_ID, CREDENTIAL_ID)]
        encrypted = [{"id": key, "type": "httpHeaderAuth", "data": secrets.token_hex(48)}
                     for key in (STATUS_ID, CREDENTIAL_ID)]
        verifier = INACTIVE_EXPORT_JS + EXPORT_JS.read_text() + r'''
const fs = require("node:fs");
const x = JSON.parse(fs.readFileSync(0, "utf8"));
const ans = jointExportMatches(x.input, x.exp, JSON.stringify(x.exp), [x.wf],
  JSON.stringify([x.wf]), x.fixture, x.fixture.id);
console.log(String(ans));
'''
        def check(exp, wf, expected):
            data = json.dumps(dict(input=input_values, exp=exp, wf=wf, fixture=fixture))
            result = subprocess.run(["node", "-e", verifier], input=data, text=True,
                                    capture_output=True, check=True, timeout=10)
            self.assertEqual(result.stdout.strip(), str(expected).lower())

        check(encrypted, fixture, True)
        reordered = copy.deepcopy(fixture)
        reordered["nodes"].reverse()
        reordered["connections"] = dict(reversed(list(reordered["connections"].items())))
        check(list(reversed(encrypted)), reordered, True)
        for malformed_id in (None, 42, [CREDENTIAL_ID], "unexpected"):
            bad = copy.deepcopy(encrypted)
            bad[1]["id"] = malformed_id
            check(bad, fixture, False)
        check([None, encrypted[1]], fixture, False)
        bad = copy.deepcopy(encrypted)
        bad[1]["id"] = STATUS_ID
        check(bad, fixture, False)
        bad = copy.deepcopy(encrypted)
        bad[0]["data"] = input_values[0]["data"]["value"]
        check(bad, fixture, False)
        bad = copy.deepcopy(encrypted)
        bad[1]["data"] = bad[0]["data"]
        check(bad, fixture, False)
        for mutate in (
            lambda w: w.update(active=True, activeVersionId=None),
            lambda w: w["connections"]["Gate permits review"]["main"][1][0].update(node="Review HTTPS"),
            lambda w: w["nodes"][1]["credentials"]["httpHeaderAuth"].update(id=CREDENTIAL_ID),
            lambda w: w["nodes"][4]["parameters"]["options"].update(allowUnauthorizedCerts=True),
            lambda w: w["nodes"][4].update(retryOnFail=True),
            lambda w: w["settings"].update(saveManualExecutions=True),
        ):
            bad_wf = copy.deepcopy(fixture)
            mutate(bad_wf)
            check(encrypted, bad_wf, False)

    def test_result_proof_requires_correct_branch_after_execution(self):
        prefix = "\n".join(MARKERS) + "\n"
        for marker in (BLOCKED, REVIEWED, DENIED):
            result = SimpleNamespace(returncode=0, stdout=prefix + json.dumps({"proof": marker}))
            verify_joint_execution(require, marker, result)
        with self.assertRaises(ValueError):
            verify_joint_execution(require, BLOCKED, SimpleNamespace(
                returncode=0, stdout=prefix + json.dumps({"proof": REVIEWED})))
        with self.assertRaises(ValueError):
            verify_joint_execution(require, BLOCKED, SimpleNamespace(
                returncode=0, stdout=json.dumps({"proof": BLOCKED}) + "\n" + prefix))
        with self.assertRaises(ValueError):
            verify_joint_execution(require, REVIEWED, SimpleNamespace(
                returncode=0, stdout=prefix + json.dumps({"proof": REVIEWED}) + INVALID))
        with self.assertRaises(ValueError):
            verify_joint_execution(require, REVIEWED, SimpleNamespace(
                returncode=0, stdout=prefix + json.dumps({"proof": REVIEWED}) + BLOCKED))

    def test_tls_refusal_requires_certificate_error(self):
        prefix = "\n".join(MARKERS) + "\n"
        verify_joint_execution(require, None, SimpleNamespace(
            returncode=1, stdout=prefix + "UNABLE_TO_VERIFY_LEAF_SIGNATURE"))
        for code, suffix in ((1, "ETIMEDOUT"), (0, "UNABLE_TO_VERIFY_LEAF_SIGNATURE"),
                             (1, "UNABLE_TO_VERIFY_LEAF_SIGNATURE " + BLOCKED)):
            with self.subTest(code=code, suffix=suffix), self.assertRaises(ValueError):
                verify_joint_execution(require, None, SimpleNamespace(returncode=code, stdout=prefix + suffix))

    def test_trust_selection_and_expected_branch(self):
        for case in ("stopped", "quota", "stoprestored", "statusbad"):
            plan = scenario_plan(case, status(True, 2), {})
            self.assertEqual(plan[-2:], (BLOCKED, ("bridge",)))
        self.assertEqual(scenario_plan("allowed", status(), {})[-2:], (REVIEWED, ("bridge", "review")))
        self.assertEqual(scenario_plan("reviewbad", status(), {})[-2:], (DENIED, ("bridge", "review")))
        self.assertEqual(scenario_plan("statusuntrusted", status(), {})[-2:], (None, ("review",)))
        self.assertEqual(scenario_plan("reviewuntrusted", status(), {})[-2:], (None, ("bridge",)))
        self.assertEqual(scenario_plan("statusbad", status(), {})[:2], (401, {"error": "unauthorized"}))

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for gate predicate")
    def test_gate_requires_exact_stopped_quota_and_simulation_semantics(self):
        code = "const $json=JSON.parse(require('node:fs').readFileSync(0,'utf8')); console.log(String(" + GATE[4:-3] + "));"
        cases = [(200, status(), True), (200, status(True, 2), False),
                 (200, status(False, 1), False), (401, {"error": "unauthorized"}, False),
                 (200, {**status(), "mode": "live"}, False),
                 (200, {**status(), "emergency_stop": 0}, False),
                 (200, {**status(), "daily_limit": "2"}, False),
                 (200, {**status(), "simulated_today": -1}, False),
                 (200, {**status(), "applications_sent": 1}, False)]
        for http_code, body, expected in cases:
            result = subprocess.run(["node", "-e", code],
                                    input=json.dumps({"statusCode": http_code, "body": body}),
                                    text=True, capture_output=True, check=True, timeout=10)
            self.assertEqual(result.stdout.strip(), str(expected).lower())

    def test_native_scenarios_restore_stop_and_quota(self):
        state = {}
        cases = []
        def controls(stop, limit):
            state.clear()
            state.update(status(stop, limit))
        def run_case(case, snapshot):
            cases.append((case, dict(snapshot)))
        native_joint_scenarios(require, controls, lambda: dict(state), lambda: "unchanged", run_case)
        self.assertEqual([x[0] for x in cases],
                         ["stopped", "allowed", "statusbad", "reviewbad", "statusuntrusted",
                          "reviewuntrusted", "quota", "stoprestored"])
        self.assertIs(state["emergency_stop"], True)
        self.assertEqual(state["daily_limit"], 1)
        self.assertEqual(state["applications_sent"], 0)

    def test_native_scenarios_reject_mutation(self):
        values = iter(["initial", "changed"])
        with self.assertRaisesRegex(ValueError, "changed business data"):
            native_joint_scenarios(require, lambda *_: None, lambda: status(True, 2),
                                   lambda: next(values), lambda *_: None)


if __name__ == "__main__":
    unittest.main()
