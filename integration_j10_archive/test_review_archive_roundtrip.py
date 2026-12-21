"""Disposable J02 CI proof with real rendering and age; synthetic data only."""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from scripts.review_archive_store import ArchiveDestination, publish_review_archive
from test_review_batch import ReadRepository, OFFER


class ReviewArchiveRoundtrip(unittest.TestCase):
    def key(self, directory, name):
        identity = directory / name
        subprocess.run(["/usr/bin/age-keygen", "-o", str(identity)], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
        self.assertEqual(identity.stat().st_mode & 0o777, 0o600)
        public = subprocess.run(["/usr/bin/age-keygen", "-y", str(identity)],
                                check=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=15)
        return identity, public.stdout.decode("ascii").strip()

    def decrypt(self, ciphertext, identity):
        return subprocess.run(["/usr/bin/age", "--decrypt", "--identity", str(identity)],
                              input=ciphertext, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=30, check=False)

    def test_real_pdf_age_roundtrip_and_refusals(self):
        repo = ReadRepository()
        with TemporaryDirectory(prefix="careerops-archive-ci-") as tmp:
            directory = Path(tmp)
            identity, recipient = self.key(directory, "fixture.agekey")
            other, _ = self.key(directory, "wrong.agekey")
            # Real publication path, with the key files outside the archive directory.
            archives = directory / "archives"
            archives.mkdir(mode=0o700)
            fd = os.open(archives, os.O_RDONLY | os.O_DIRECTORY)
            try:
                name = publish_review_archive(
                    repo, [OFFER],
                    destination=ArchiveDestination(repo.tenant_id, recipient),
                    directory_fd=fd,
                )
            finally:
                os.close(fd)
            self.assertRegex(name, r"^review-[0-9a-f]{32}\.age$")
            archive = archives / name
            encrypted = archive.read_bytes()
            self.assertTrue(encrypted.startswith(b"age-encryption.org/v1\n"))
            self.assertNotIn(b"Fictional Co", encrypted)
            self.assertNotIn(b"%PDF-", encrypted)
            self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
            self.assertEqual(archive.stat().st_nlink, 1)
            self.assertEqual({p.name for p in archives.iterdir()}, {name})
            restored = self.decrypt(archive.read_bytes(), identity)
            self.assertEqual(restored.returncode, 0)
            envelope = json.loads(restored.stdout)
            self.assertEqual(envelope["schema"], "careerops.review-archive/v1")
            self.assertEqual(envelope["tenant_id"], repo.tenant_id)
            self.assertIs(envelope["requires_review"], True)
            self.assertEqual(envelope["reservations_created"], 0)
            self.assertEqual(envelope["applications_sent"], 0)
            self.assertEqual(len(envelope["drafts"]), 1)
            draft = envelope["drafts"][0]
            pdf = base64.b64decode(draft["pdf_base64"], validate=True)
            self.assertTrue(pdf.startswith(b"%PDF-"))
            self.assertTrue(pdf.rstrip().endswith(b"%%EOF"))
            self.assertEqual(sha256(pdf).hexdigest(), draft["cv_sha256"])
            message = (draft["subject"] + "\n" + draft["body"]).encode()
            self.assertEqual(sha256(message).hexdigest(), draft["message_sha256"])
            self.assertEqual(draft["documentary_version"], repo.document["version"])
            self.assertEqual(draft["qualification_version"], repo.profile["version"])
            self.assertEqual(draft["offer"]["external_id"], OFFER.external_id)
            self.assertTrue(set(draft["evidence_ids"]) <= set(draft["selected_fact_ids"]))
            self.assertNotEqual(self.decrypt(encrypted, other).returncode, 0)
            for damaged in (encrypted[:-1], encrypted[:-1] + bytes([encrypted[-1] ^ 1])):
                self.assertNotEqual(self.decrypt(damaged, identity).returncode, 0)
            self.assertEqual({p.name for p in directory.iterdir()},
                             {"archives", "fixture.agekey", "wrong.agekey"})
        self.assertEqual(repo.state["simulated_today"], 0)
        self.assertEqual(repo.state["applications_sent"], 0)


if __name__ == "__main__":
    unittest.main()
