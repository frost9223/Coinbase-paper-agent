"""Synthetic-only encryption helper. No external credential inputs."""
import hashlib
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest() if hasattr(
            hashlib, "file_digest"
        ) else hashlib.sha256(stream.read()).digest()


def round_trip(source, directory):
    gpg = shutil.which("gpg")
    if not gpg:
        raise RuntimeError("GnuPG is required")
    home = directory / "gnupg"
    home.mkdir(mode=0o700)
    cipher = directory / "fixture.gpg"
    restored = directory / "decrypted.dump"
    phrase = secrets.token_urlsafe(48) + "\n"
    base = [gpg, "--homedir", str(home), "--batch", "--no-tty",
            "--pinentry-mode", "loopback", "--passphrase-fd", "0"]
    for args in (
        ["--symmetric", "--cipher-algo", "AES256", "--output", str(cipher), str(source)],
        ["--decrypt", "--output", str(restored), str(cipher)],
    ):
        subprocess.run(base + args, input=phrase, text=True, check=True,
                       capture_output=True, timeout=60,
                       env={"PATH": "/usr/bin:/bin", "HOME": str(directory), "LANG": "C"})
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
