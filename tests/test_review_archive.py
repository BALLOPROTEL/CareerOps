import base64
from dataclasses import replace
import json
import subprocess
import unittest
from unittest.mock import patch

from scripts.review_archive import encrypt_review_archive, MAX_PDF_BYTES
from test_review_batch import ReadRepository, OFFER, bundle

RECIPIENT = "age1" + "q" * 58
CIPHERTEXT = b"age-encryption.org/v1\nfixture"


class ReviewArchiveTests(unittest.TestCase):
    def setUp(self):
        self.repo = ReadRepository()

    def archive(self, offers=(OFFER,), draft=None):
        with patch("careerops.review_batch.compose_draft", return_value=draft or bundle()):
            with patch("scripts.review_archive.subprocess.run",
                       return_value=subprocess.CompletedProcess([], 0, CIPHERTEXT)) as age:
                result = encrypt_review_archive(self.repo, offers, recipient=RECIPIENT)
        return result, age

    def test_encrypted_only_and_review_data(self):
        result, age = self.archive()
        self.assertEqual(result, CIPHERTEXT)
        age.assert_called_once()
        self.assertEqual(age.call_args.args[0],
                         ["/usr/bin/age", "--encrypt", "--recipient", RECIPIENT])
        args = age.call_args.kwargs
        self.assertEqual(args["stderr"], subprocess.DEVNULL)
        payload = json.loads(args["input"])
        self.assertTrue(payload["requires_review"])
        self.assertEqual(payload["tenant_id"], self.repo.tenant_id)
        self.assertEqual(payload["applications_sent"], 0)
        self.assertEqual(payload["reservations_created"], 0)
        self.assertEqual(len(payload["drafts"]), 1)
        record = payload["drafts"][0]
        self.assertEqual(base64.b64decode(record["pdf_base64"]), bundle().pdf)
        self.assertEqual(record["cv_sha256"], bundle().cv_sha256)
        self.assertEqual(record["message_sha256"], bundle().message_sha256)
        self.assertEqual(record["body"], bundle().message.body)
        self.assertNotIn("description", record["offer"])
        self.assertNotIn("url", record["offer"])
        self.assertEqual(self.repo.state["simulated_today"], 0)

    def test_invalid_key_or_stop_never_invokes_age(self):
        with patch("scripts.review_archive.subprocess.run") as age:
            for recipient in ("", "--output", RECIPIENT + "\n", None):
                with self.assertRaises(ValueError):
                    encrypt_review_archive(self.repo, [OFFER], recipient=recipient)
            self.repo.state["emergency_stop"] = True
            with self.assertRaises(PermissionError):
                encrypt_review_archive(self.repo, [OFFER], recipient=RECIPIENT)
            age.assert_not_called()

    def test_empty_archive_rejected(self):
        with self.assertRaises(ValueError):
            self.archive(())

    def test_invalid_digest_rejected(self):
        with self.assertRaises(ValueError):
            self.archive(draft=replace(bundle(), cv_sha256="changed"))

    def test_oversized_pdf_rejected(self):
        from hashlib import sha256
        pdf = b"%PDF-" + b"x" * MAX_PDF_BYTES
        with self.assertRaises(ValueError):
            self.archive(draft=replace(bundle(), pdf=pdf, cv_sha256=sha256(pdf).hexdigest()))

    def test_duplicate_only_one_draft(self):
        result, age = self.archive((OFFER, replace(OFFER, source="other", external_id="2")))
        self.assertEqual(result, CIPHERTEXT)
        self.assertEqual(len(json.loads(age.call_args.kwargs["input"])["drafts"]), 1)

    def test_key_error_process_failure_or_invalid_output_fail_closed(self):
        outcomes = [
            subprocess.CompletedProcess([], 1, b""),
            subprocess.CompletedProcess([], 0, b"not encrypted"),
            FileNotFoundError(),
            subprocess.TimeoutExpired(["age"], 30),
        ]
        for outcome in outcomes:
            with self.subTest(outcome=type(outcome)):
                kwargs = {"side_effect": outcome} if isinstance(outcome, Exception) else {"return_value": outcome}
                with patch("careerops.review_batch.compose_draft", return_value=bundle()):
                    with patch("scripts.review_archive.subprocess.run", **kwargs):
                        with self.assertRaisesRegex(RuntimeError, "^Review archive encryption failed$"):
                            encrypt_review_archive(self.repo, [OFFER], recipient=RECIPIENT)

    def test_gate_change_during_encryption_discards_ciphertext(self):
        def encrypt(*args, **kwargs):
            self.repo.state["emergency_stop"] = True
            return subprocess.CompletedProcess([], 0, CIPHERTEXT)
        with patch("careerops.review_batch.compose_draft", return_value=bundle()):
            with patch("scripts.review_archive.subprocess.run", side_effect=encrypt):
                with self.assertRaises(PermissionError):
                    encrypt_review_archive(self.repo, [OFFER], recipient=RECIPIENT)


if __name__ == "__main__":
    unittest.main()
