"""Exercise both TLS transports using a disposable loopback relay and generated test certificate."""

import os
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
from email import policy
from email.parser import BytesParser
from pathlib import Path
from queue import Queue

from aiosmtpd.controller import Controller

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Capture:
    def __init__(self):
        self.received = Queue()

    async def handle_DATA(self, server, session, envelope):
        self.received.put((envelope.rcpt_tos, envelope.content))
        return "250 OK"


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
    with app.app_context():
        app.config.update(
            MAIL_MODE="smtp",
            MAIL_FROM="north-signal@example.invalid",
            SECRET_KEY=secrets.token_hex(32),
            SMTP_HOST="127.0.0.1",
            SMTP_USERNAME="",
            SMTP_PASSWORD="",
        )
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
            finally:
                relay.stop()
    print("Passed STARTTLS and implicit TLS delivery to a loopback relay.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        check(tmp)
