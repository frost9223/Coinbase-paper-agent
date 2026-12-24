"""Unit tests use dummy bytes. The PostgreSQL 17 rehearsal exercises GnuPG."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from recovery import verify_archive as archive


@unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "POSIX archive check")
class ArchiveTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = root / "copy.gpg"
        self.file.write_bytes(b"synthetic bytes")
        self.expected = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.gpg = self.enterContext(patch.object(archive.subprocess, "run"))
        self.success = subprocess.CompletedProcess(
            [], 0, b"[GNUPG:] DECRYPTION_OKAY\n[GNUPG:] END_DECRYPTION\n")
        self.gpg.return_value = self.success

    def test_matching_copy_uses_prompt_and_discards_plaintext(self):
        archive.verify(self.file, self.expected.upper())
        (command,), kwargs = self.gpg.call_args
        self.assertEqual(command[command.index("--output") + 1], os.devnull)
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertNotIn(str(self.file), command)
        self.assertNotIn("--passphrase-fd", command)
        self.assertIn("--no-symkey-cache", command)
        self.assertTrue(kwargs["stdin"].closed)

    def test_refuse_missing_empty_or_linked_file_without_decrypting(self):
        link = self.file.with_name("alias")
        link.symlink_to(self.file)
        with self.assertRaises(OSError):
            archive.verify(link, self.expected)
        self.file.write_bytes(b"")
        with self.assertRaisesRegex(archive.ArchiveError, "empty"):
            archive.verify(self.file, hashlib.sha256(b"").hexdigest())
        self.file.unlink()
        with self.assertRaises(OSError):
            archive.verify(self.file, self.expected)
        self.gpg.assert_not_called()

    def test_refuse_modified_bytes_and_bad_checksum_before_decryption(self):
        for expected in ("", "g" * 64, self.expected[:63], self.expected + "0", "0" * 64):
            with self.assertRaises(archive.ArchiveError):
                archive.verify(self.file, expected)
        self.file.write_bytes(b"synthetic byteS")
        with self.assertRaisesRegex(archive.ArchiveError, "mismatch"):
            archive.verify(self.file, self.expected)
        self.gpg.assert_not_called()

    def test_exit_zero_alone_is_insufficient_and_diagnostics_stay_private(self):
        ok = self.success.stdout
        for code, output in [(0, b"private data"), (0, b"[GNUPG:] DECRYPTION_OKAY\n"),
                             (0, ok * 2), (0, ok + b"[GNUPG:] DECRYPTION_FAILED\n"), (2, ok)]:
            self.gpg.return_value = subprocess.CompletedProcess([], code, output, b"private diagnostic")
            with self.assertRaises(archive.ArchiveError) as error:
                archive.verify(self.file, self.expected)
            self.assertNotIn("private", str(error.exception))

    def test_replacement_during_verification_is_refused(self):
        def replace(*args, **kwargs):
            self.assertEqual(kwargs["stdin"].read(), b"synthetic bytes")
            replacement = self.file.with_name("other")
            replacement.write_bytes(b"synthetic bytes")
            replacement.replace(self.file)
            return self.success

        self.gpg.side_effect = replace
        with self.assertRaisesRegex(archive.ArchiveError, "changed"):
            archive.verify(self.file, self.expected)
