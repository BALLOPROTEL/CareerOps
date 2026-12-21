"""Pure tests of CI fixture construction and proof acceptance; no Docker."""
from types import SimpleNamespace
import unittest
from scripts.ci_review_n8n_fixture import (HOST, MARKERS, CREDENTIAL_ID, workflow, verify_execution)


def require(ok, label):
    if not ok:
        raise ValueError(label)


class ReviewN8nFixtureTests(unittest.TestCase):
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
