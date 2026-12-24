"""Synthetic-only encryption helper. No external credential inputs."""
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile

from verify_archive import ArchiveError, verify


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest() if hasattr(
            hashlib, "file_digest"
        ) else hashlib.sha256(stream.read()).digest()


def verify_synthetic_copy(cipher, home, phrase):
    """Supply the disposable secret to GnuPG without an argument or a key file."""
    expected = digest(cipher).hex()
    copy = cipher.with_name("copy.gpg")
    shutil.copyfile(cipher, copy)
    reader, writer = os.pipe()
    with os.fdopen(reader, "rb") as pipe:
        with os.fdopen(writer, "wb") as send:
            send.write(phrase.encode("ascii"))
        verify(copy, expected, fixture_home=home, fixture_fd=pipe.fileno())
    with copy.open("r+b") as stream:
        stream.truncate(copy.stat().st_size - 1)
    try:
        verify(copy, expected)
    except ArchiveError as exc:
        if "checksum mismatch" not in str(exc):
            raise
    else:
        raise RuntimeError("A truncated copy passed verification")
    copy.unlink()


def round_trip(source, directory):
    gpg = shutil.which("gpg")
    if not gpg:
        raise RuntimeError("GnuPG is required")
    home = directory / "gnupg"
    home.mkdir(mode=0o700)
    cipher = directory / "fixture.gpg"
    restored = directory / "decrypted.dump"
    phrase = secrets.token_urlsafe(48) + "\n"
    base = [gpg, "--homedir", str(home), "--batch", "--no-tty", "--no-symkey-cache",
            "--pinentry-mode", "loopback", "--passphrase-fd", "0"]

    def run(*args):
        subprocess.run([*base, *args], input=phrase, text=True, check=True,
                       capture_output=True, timeout=60,
                       env={"PATH": "/usr/bin:/bin", "HOME": str(directory), "LANG": "C"})

    run("--symmetric", "--cipher-algo", "AES256", "--output", str(cipher), str(source))
    verify_synthetic_copy(cipher, home, phrase)
    run("--decrypt", "--output", str(restored), str(cipher))
    if digest(source) != digest(restored):
        raise RuntimeError("SHA-256 round trip mismatch")
    if source.read_bytes() in cipher.read_bytes():
        raise RuntimeError("Plaintext appeared in ciphertext")
    return restored


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="north-encryption-") as tmp:
        root = Path(tmp)
        source = root / "synthetic"
        source.write_bytes(b"NORTH SIGNAL synthetic backup fixture\n")
        round_trip(source, root)
    print("PASS: AES-256 encryption/decryption and SHA-256 comparison")
