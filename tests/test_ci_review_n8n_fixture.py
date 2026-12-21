"""Pure tests of CI fixture construction and proof acceptance; no Docker."""
from types import SimpleNamespace
import unittest
import json
import shutil
import subprocess
from unittest.mock import patch
from scripts.ci_review_n8n_fixture import (HOST, MARKERS, CREDENTIAL_ID, PIN, INACTIVE_EXPORT_JS, acquire_pinned, owner_bootstrap_hash, pull_category, workflow, verify_execution)


def require(ok, label):
    if not ok:
        raise ValueError(label)


class ReviewN8nFixtureTests(unittest.TestCase):
    def test_pinned_pull_retries_same_digest(self):
        outcomes = iter([SimpleNamespace(stdout="", stderr="503 Service Unavailable", returncode=1),
                         SimpleNamespace(stdout="", stderr="", returncode=0),
                         SimpleNamespace(stdout="sha256:" + "a" * 64, stderr="", returncode=0)])
        calls, pauses = [], []
        def docker(label, *args, **kwargs):
            calls.append(args)
            return next(outcomes)
        self.assertEqual(acquire_pinned(docker, require, pause=pauses.append), "sha256:" + "a" * 64)
        self.assertEqual(calls[:2], [("pull", PIN), ("pull", PIN)])
        self.assertEqual(calls[-1][-1], PIN)
        self.assertEqual(pauses, [15])

    def test_pinned_pull_refuses_invalid_digest_or_auth(self):
        for error in ("manifest unknown", "unauthorized", "digest mismatch", "x509 certificate error",
                      "503 Service Unavailable: x509 certificate error", "timeout: unauthorized",
                      "429 too many requests: manifest unknown"):
            with self.subTest(error=error):
                calls = []
                def docker(label, *args, **kwargs):
                    calls.append(args)
                    return SimpleNamespace(stdout="", stderr=error, returncode=1)
                with self.assertRaises(ValueError):
                    acquire_pinned(docker, require, pause=lambda _: self.fail("Unexpected retry"))
                self.assertEqual(calls, [("pull", PIN)])
        self.assertEqual(pull_category(SimpleNamespace(stdout="", stderr="toomanyrequests", returncode=1)), "rate-limit")

    def test_pinned_pull_is_bounded(self):
        calls, pauses = [], []
        def docker(label, *args, **kwargs):
            calls.append(args)
            return SimpleNamespace(stdout="", stderr="connection reset", returncode=1)
        with self.assertRaises(ValueError):
            acquire_pinned(docker, require, pause=pauses.append)
        self.assertEqual(calls, [("pull", PIN)] * 3)
        self.assertEqual(pauses, [15, 45])

    def test_owner_hash_rejects_bad_generator_output(self):
        with patch("scripts.ci_review_n8n_fixture.subprocess.run") as run:
            run.return_value = SimpleNamespace(stdout="invalid", returncode=0)
            with self.assertRaises(ValueError):
                owner_bootstrap_hash(require)
            self.assertEqual(run.call_args.args[0][:3], ["/usr/bin/python3", "-I", "-c"])
            self.assertTrue(run.call_args.kwargs["capture_output"])

    def test_inactive_manual_workflow(self):
        fixture = workflow("stopped", 409, {"error": "review_blocked"}, HOST)
        self.assertIs(fixture["active"], False)
        self.assertEqual(len(fixture["nodes"]), 5)
        request = fixture["nodes"][1]
        self.assertEqual(request["credentials"]["httpHeaderAuth"]["id"], CREDENTIAL_ID)
        self.assertEqual(request["parameters"]["method"], "POST")
        self.assertNotIn("headerParameters", request["parameters"])
        self.assertNotIn("bodyParameters", request["parameters"])
        self.assertFalse(request["parameters"]["options"]["redirect"]["redirect"]["followRedirects"])
        exact = fixture["nodes"][2]["parameters"]["conditions"]["conditions"][0]["leftValue"]
        self.assertIn("statusCode === 409", exact)
        self.assertIn('body.error === "review_blocked"', exact)
        self.assertIn("Object.keys($json.body).length === 1", exact)

    @unittest.skipUnless(shutil.which("node"), "Node.js required for export predicate")
    def test_inactive_export_rejects_contradictory_and_missing_state(self):
        cases = [
            ({"active": False}, True),
            ({"activeVersionId": None}, True),
            ({"active": False, "activeVersionId": None}, True),
            ({"active": True, "activeVersionId": None}, False),
            ({"active": False, "activeVersionId": "published"}, False),
            ({"active": False, "activeVersionId": ""}, False),
            ({"active": None, "activeVersionId": None}, False),
            ({}, False),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                code = INACTIVE_EXPORT_JS + "\nconsole.log(inactiveExport(" + json.dumps(value) + "));"
                result = subprocess.run(["node", "-e", code], check=True, capture_output=True,
                                        text=True, timeout=10)
                self.assertEqual(result.stdout.strip(), str(expected).lower())


    def test_unexpected_host(self):
        with self.assertRaises(ValueError):
            workflow("case", 200, {}, "external.invalid")

    def test_proof(self):
        proof = '\n'.join(MARKERS) + '\n{"proof":"CAREEROPS_N8N_RESPONSE_EXACT"}'
        verify_execution(require, "allowed", SimpleNamespace(stdout=proof, stderr="", returncode=0))
        with self.assertRaises(ValueError):
            verify_execution(require, "allowed", SimpleNamespace(stdout=proof, stderr="", returncode=1))
        with self.assertRaises(ValueError):
            verify_execution(require, "allowed", SimpleNamespace(stdout="\n".join(reversed(MARKERS)) + '\n' + proof, stderr="", returncode=0))

    def test_marker_before_execution_is_not_proof(self):
        pre = '{"proof":"CAREEROPS_N8N_RESPONSE_EXACT"}\n'
        with self.assertRaises(ValueError):
            verify_execution(require, "allowed", SimpleNamespace(stdout=pre + '\n'.join(MARKERS) + '\n', stderr="", returncode=0))

    def test_tls_failure_requires_specific_evidence(self):
        prefix = '\n'.join(MARKERS) + '\n'
        verify_execution(require, "wronghost", SimpleNamespace(stdout=prefix + "ERR_TLS_CERT_ALTNAME_INVALID", stderr="", returncode=1))
        verify_execution(require, "untrusted", SimpleNamespace(stdout=prefix + "UNABLE_TO_VERIFY_LEAF_SIGNATURE", stderr="", returncode=1))
        with self.assertRaises(ValueError):
            verify_execution(require, "untrusted", SimpleNamespace(stdout=prefix + "ETIMEDOUT", stderr="", returncode=1))
        with self.assertRaises(ValueError):
            verify_execution(require, "wronghost", SimpleNamespace(stdout=prefix + "ERR_TLS_CERT_ALTNAME_INVALID", stderr="", returncode=0))


if __name__ == "__main__":
    unittest.main()
