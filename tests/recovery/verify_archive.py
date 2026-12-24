"""Check one encrypted copy offline. This does not verify database contents or restore data."""
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


class ArchiveError(Exception):
    """Messages are safe to print without disclosing file names or GnuPG output."""


def check_copy(source, expected):
    """Match the encrypted bytes against an independent record before opening GnuPG."""
    if not re.fullmatch(r"[a-fA-F0-9]{64}", expected):
        raise ArchiveError("Expected a single SHA-256 value of 64 hexadecimal characters.")
    if not source.read(1):
        raise ArchiveError("The encrypted file is empty.")
    source.seek(0)
    if hashlib.file_digest(source, "sha256").hexdigest() != expected.lower():
        raise ArchiveError("Encrypted file checksum mismatch. Stop before decryption.")
    source.seek(0)


def check_decryption(source, *, fixture_home=None, fixture_fd=None):
    # Feed the open file directly to GnuPG. No archive name on the command line,
    # no embedded output paths, no plaintext capture and no diagnostic logging.
    command = ["gpg", "--no-options", "--no-symkey-cache", "--no-auto-key-retrieve",
               "--status-fd", "1", "--output", os.devnull, "--yes"]
    descriptors = ()
    # Only the isolated rehearsal provides a generated passphrase through a pipe.
    # The command-line tool always uses the owner's normal GnuPG prompt.
    if fixture_fd is not None:
        command += ["--homedir", str(fixture_home), "--batch", "--no-tty",
                    "--pinentry-mode", "loopback", "--passphrase-fd", str(fixture_fd)]
        descriptors = (fixture_fd,)
    result = subprocess.run(command + ["--decrypt"], stdin=source, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, pass_fds=descriptors, timeout=300)
    events = [line.split()[1] for line in result.stdout.splitlines()
              if line.startswith(b"[GNUPG:] ") and len(line.split()) > 1]
    if (result.returncode != 0 or events.count(b"DECRYPTION_OKAY") != 1
            or events.count(b"END_DECRYPTION") != 1 or b"DECRYPTION_FAILED" in events):
        raise ArchiveError("GnuPG did not confirm decryption of one encrypted message.")


def verify(path, expected, *, fixture_home=None, fixture_fd=None):
    # Reject links and special files before reading. Keep one descriptor across
    # both operations so replacing a path cannot switch the input to GnuPG.
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as source:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise ArchiveError("Choose one regular encrypted file.")
        check_copy(source, expected)
        check_decryption(source, fixture_home=fixture_home, fixture_fd=fixture_fd)
        after = os.stat(path, follow_symlinks=False)
        if (not os.path.samestat(before, after) or before.st_size != after.st_size
                or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
            raise ArchiveError("File changed during verification. Check a stable copy.")


def main():
    if len(sys.argv) != 2 or not sys.stdin.isatty() or not hasattr(os, "O_NOFOLLOW"):
        sys.exit("Use a private Linux or macOS terminal. Run verify_archive.py with one archive path.")
    try:
        expected = input("Original SHA-256 of the encrypted file (never a passphrase): ").strip()
        verify(Path(sys.argv[1]), expected)
    except ArchiveError as exc:
        sys.exit(str(exc))
    except (EOFError, KeyboardInterrupt, OSError, subprocess.TimeoutExpired):
        sys.exit("Check incomplete. Check the file, GnuPG installation and private terminal.")
    print("Encrypted copy matches and decrypts. Contents and database restoration remain unverified.")


if __name__ == "__main__":
    main()
