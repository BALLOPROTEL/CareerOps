import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.review_archive_store import (
    ArchiveDestination, ArchivePublicationUncertain, publish_review_archive,
)
from test_review_archive import CIPHERTEXT, RECIPIENT
from test_review_batch import OFFER, ReadRepository


class ReviewArchiveStoreTests(unittest.TestCase):
    def setUp(self):
        self.repo = ReadRepository()
        self.destination = ArchiveDestination(self.repo.tenant_id, RECIPIENT)
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)

    def publish(self, **kwargs):
        options = {"destination": self.destination, "directory_fd": self.fd, **kwargs}
        return publish_review_archive(self.repo, [OFFER], **options)

    def test_ciphertext_only_private_and_unique(self):
        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT) as encrypt:
            names = [self.publish(), self.publish()]
        self.assertNotEqual(*names)
        self.assertEqual(encrypt.call_count, 2)
        for name in names:
            self.assertRegex(name, r"^review-[0-9a-f]{32}\.age$")
            path = self.directory / name
            self.assertEqual(path.read_bytes(), CIPHERTEXT)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(path.stat().st_nlink, 1)
        self.assertEqual(set(p.name for p in self.directory.iterdir()), set(names))
        self.assertEqual(self.repo.state["simulated_today"], 0)

    def test_wrong_tenant_and_nonprivate_directory_block_before_encryption(self):
        with patch("scripts.review_archive_store.encrypt_review_archive") as encrypt:
            with self.assertRaises(PermissionError):
                self.publish(destination=ArchiveDestination(
                    "00000000-0000-4000-8000-000000000099", RECIPIENT))
            self.directory.chmod(0o750)
            with self.assertRaises(PermissionError):
                self.publish()
            encrypt.assert_not_called()
        self.assertFalse(list(self.directory.iterdir()))

    def test_non_directory_descriptor_is_refused(self):
        file = self.directory / "fixture"
        file.write_bytes(b"fixture")
        with file.open("rb") as stream:
            with patch("scripts.review_archive_store.encrypt_review_archive") as encrypt:
                with self.assertRaises(PermissionError):
                    self.publish(directory_fd=stream.fileno())
                encrypt.assert_not_called()

    def test_existing_final_is_never_overwritten(self):
        token = "1" * 32
        final = self.directory / ("review-" + token + ".age")
        final.write_bytes(b"existing")
        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.secrets.token_hex", return_value=token):
                with self.assertRaises(FileExistsError):
                    self.publish()
        self.assertEqual(final.read_bytes(), b"existing")
        self.assertEqual(list(self.directory.iterdir()), [final])

    def test_pending_symlink_is_never_followed_or_removed(self):
        token = "2" * 32
        target = self.directory / "target"
        target.write_bytes(b"untouched")
        pending = self.directory / (".pending-" + token)
        pending.symlink_to(target)
        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.secrets.token_hex", return_value=token):
                with self.assertRaises(FileExistsError):
                    self.publish()
        self.assertEqual(target.read_bytes(), b"untouched")
        self.assertTrue(pending.is_symlink())

    def test_stop_after_ciphertext_before_link_cleans_pending(self):
        original = os.fsync

        def sync(fd):
            original(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.repo.state["emergency_stop"] = True

        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.os.fsync", side_effect=sync):
                with self.assertRaises(PermissionError):
                    self.publish()
        self.assertFalse(list(self.directory.iterdir()))

    def test_profile_change_before_link_discards_pending(self):
        original = os.fsync

        def sync(fd):
            original(fd)
            if stat.S_ISREG(os.fstat(fd).st_mode):
                self.repo.profile["version"] += 1

        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.os.fsync", side_effect=sync):
                with self.assertRaises(PermissionError):
                    self.publish()
        self.assertFalse(list(self.directory.iterdir()))

    def test_write_sync_failure_before_link_cleans_pending(self):
        original = os.fsync

        def sync(fd):
            if stat.S_ISREG(os.fstat(fd).st_mode):
                raise OSError("fixture disk sync error")
            original(fd)

        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.os.fsync", side_effect=sync):
                with self.assertRaises(OSError):
                    self.publish()
        self.assertFalse(list(self.directory.iterdir()))

    def test_encryption_failure_publishes_nothing(self):
        with patch("scripts.review_archive_store.encrypt_review_archive", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.publish()
        self.assertFalse(list(self.directory.iterdir()))

    def test_link_failure_cleans_pending(self):
        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.os.link", side_effect=OSError):
                with self.assertRaises(OSError):
                    self.publish()
        self.assertFalse(list(self.directory.iterdir()))

    def test_post_link_fsync_failure_reports_uncertain_and_keeps_final(self):
        original = os.fsync

        def sync(fd):
            if list(self.directory.glob("review-*.age")):
                raise OSError("fixture fsync failure")
            original(fd)

        with patch("scripts.review_archive_store.encrypt_review_archive", return_value=CIPHERTEXT):
            with patch("scripts.review_archive_store.os.fsync", side_effect=sync):
                with self.assertRaises(ArchivePublicationUncertain) as exc:
                    self.publish()
        final = self.directory / exc.exception.archive_name
        self.assertEqual(final.read_bytes(), CIPHERTEXT)
        self.assertEqual(list(self.directory.iterdir()), [final])


if __name__ == "__main__":
    unittest.main()
