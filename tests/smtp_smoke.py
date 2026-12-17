"""Test both TLS transports and the polling mail worker against a loopback relay."""

import os
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
from pathlib import Path
from queue import Empty, Queue
from unittest.mock import patch

from aiosmtpd.controller import Controller

from account_flow import ADDRESS, extract_code, register, verify_and_recover

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class Capture:
    def __init__(self):
        self.received = Queue()

    async def handle_DATA(self, server, session, envelope):
        self.received.put((envelope.rcpt_tos, envelope.content))
        return "250 OK"


def receive_code(sink, subject):
    try:
        recipients, data = sink.received.get(timeout=15)
    except Empty:
        raise AssertionError("Worker did not deliver the expected message to the relay") from None
    mail = BytesParser(policy=policy.default).parsebytes(data)
    assert recipients == [ADDRESS] and mail["To"] == ADDRESS
    assert mail["Subject"] == subject
    return extract_code(mail.get_content())


def check_worker(app, sink):
    """Send two separate requests through the same real worker, without a hosted inbox."""
    from northsignal.db import migrate

    db = app.extensions["north_db"]
    expected = Path(os.environ["TMPDIR"]) / "mail.sqlite3"
    if db.url.get_backend_name() != "sqlite" or db.url.database != str(expected):
        raise RuntimeError("Mail rehearsal requires its temporary SQLite database")
    migrate(db)
    member, password = register(app)
    worker = subprocess.Popen(
        [sys.executable, "-m", "flask", "--app", "web", "deliver-account-mail", "--watch"],
        cwd=ROOT, env={**os.environ, "NORTH_SMTP_PORT": str(app.config["SMTP_PORT"])},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
    )
    try:
        verification, reset, new_password = verify_and_recover(
            app, member, lambda subject: receive_code(sink, subject)
        )
        assert worker.poll() is None, "Polling worker exited early"
    finally:
        worker.terminate()
        try:
            output, _ = worker.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.communicate()
            raise AssertionError("Mail worker did not stop promptly") from None
    assert sink.received.empty(), "Unexpected duplicate message"
    for value in (ADDRESS, password, new_password, app.secret_key, verification, reset,
                  verification.replace("-", ""), reset.replace("-", "")):
        assert value.encode() not in output, "Worker disclosed private account information"
    print("Passed account verification and password recovery through one polling STARTTLS worker.")


def check(tmp):
    from northsignal import account_mail
    from web import app

    cert, key = Path(tmp) / "local.crt", Path(tmp) / "local.key"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost,IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.environ["SSL_CERT_FILE"] = str(cert)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    with ExitStack() as cleanup, app.app_context():
        cleanup.callback(app.extensions["north_db"].dispose)
        for mode in ("starttls", "ssl"):
            sink = Capture()
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            options = (
                {"tls_context": tls, "require_starttls": True}
                if mode == "starttls"
                else {"ssl_context": tls}
            )
            relay = Controller(sink, hostname="127.0.0.1", port=port, **options)
            relay.start()
            try:
                app.config.update(SMTP_PORT=port, SMTP_SECURITY=mode)
                job = {
                    "purpose": "reset",
                    "account_id": "fixture",
                    "session_version": 0,
                    "id": "fixture",
                }
                account_mail.deliver_message(job, "recipient@example.invalid")
                recipients, data = sink.received.get(timeout=4)
                message = BytesParser(policy=policy.default).parsebytes(data)
                assert recipients == ["recipient@example.invalid"]
                assert message["Subject"] == "Reset your North Signal password"
                assert account_mail.code_for(job) in message.get_content().replace("-", "")
                if mode == "starttls":
                    check_worker(app, sink)
            finally:
                relay.stop()
    print("Passed STARTTLS and implicit TLS delivery to a loopback relay.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Mail checks require Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        # Sanitize before importing web. The child uses the same disposable DB and signing key.
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "WINDIR", "LANG", "LC_ALL") if k in os.environ}
        env.update(
            HOME=tmp, USERPROFILE=tmp, TMPDIR=tmp, TMP=tmp, TEMP=tmp,
            PYTHONNOUSERSITE="1", FLASK_SKIP_DOTENV="1",
            DATABASE_URL=f"sqlite:///{tmp}/mail.sqlite3", NORTH_SESSION_SECRET=secrets.token_hex(32),
            NORTH_LOCAL_HTTP="1", NORTH_SAMPLE_ONLY="1", NORTH_BETA_INVITE_ONLY="1",
            NORTH_MAIL_MODE="smtp", NORTH_MAIL_FROM="north-signal@example.invalid",
            NORTH_SMTP_HOST="127.0.0.1", NORTH_SMTP_SECURITY="starttls",
        )
        with patch.dict(os.environ, env, clear=True):
            check(tmp)
