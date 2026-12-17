"""Rehearse both account codes offline. No provider credentials or send mode."""

import json
import os
import secrets
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from account_flow import ADDRESS, extract_code, register, verify_and_recover

ROOT = Path(__file__).resolve().parents[1]
SENDER = "hello@trial.example.invalid"


def offline(event, args):
    # This runs in its own process. Stop even a transport that bypasses Requests.
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.sendmsg"}:
        raise RuntimeError("Network access is forbidden in the offline trial")


def check(tmp):
    from requests import Response
    from sqlalchemy import select

    from northsignal.db import account_mail, accounts, beta_invitations, migrate
    from web import app

    db = app.extensions["north_db"]
    if db.url.get_backend_name() != "sqlite" or db.url.database != str(tmp / "trial.sqlite3"):
        raise RuntimeError("Expected a disposable SQLite database")
    assert app.config["SAMPLE_ONLY"] and not app.config["BETA_INVITE_ONLY"]
    assert not app.config["BILLING_TEST_ENABLED"] and app.config["MAIL_MODE"] == "mailersend"
    app.testing = True
    runner = app.test_cli_runner()

    def receive(subject):
        # Let Requests serialize the real payload. Intercept before any socket opens.
        response = Response()
        response.status_code = 202
        response.headers["x-message-id"] = "simulated"
        with patch("requests.sessions.Session.send", return_value=response) as send:
            result = runner.invoke(args=["deliver-account-mail"])
        assert result.exit_code == 0 and result.output.strip() == "Delivered 1 account messages."
        assert send.call_count == 1, "Expected exactly one submission"
        request, = send.call_args.args
        opts = send.call_args.kwargs
        assert request.method == "POST" and request.url == "https://api.mailersend.com/v1/email"
        assert opts["verify"] is True and opts["allow_redirects"] is False and opts["timeout"] == (5, 10)
        assert request.headers["Authorization"] == "Bearer " + os.environ["MAILERSEND_API_TOKEN"]
        assert request.headers["Content-Type"] == "application/json"
        message = json.loads(request.body)
        assert set(message) == {"from", "to", "subject", "text"}
        assert message["from"] == {"email": SENDER, "name": "North Signal AI Analytics"}
        assert message["to"] == [{"email": ADDRESS}]
        assert message["subject"] == subject
        code = extract_code(message["text"])
        action, lifetime = {
            "Verify your North Signal email": ("Verify email on your Account page", "24 hours"),
            "Reset your North Signal password": ("Enter a code on the password recovery page", "20 minutes"),
        }[subject]
        # No additional links, secrets or unrelated account data in the outgoing body.
        assert message["text"] == (
            f"Your North Signal code is {code}.\n\n{action}. "
            f"The code expires {lifetime} after it was requested. "
            "If you did not request it, you can ignore this message.\n"
        )
        return code

    try:
        migrate(db)
        member, _ = register(app)
        verify_and_recover(app, member, receive)
        with db.connect() as conn:
            assert conn.execute(select(accounts.c.email)).scalar_one() == ADDRESS
            assert not conn.execute(select(account_mail.c.id)).first()
            assert not conn.execute(select(beta_invitations.c.account_id)).first()
    finally:
        db.dispose()


def main():
    if len(sys.argv) != 1 or not __debug__:
        sys.exit("Offline trial requires assertions and accepts no arguments.")
    sys.addaudithook(offline)
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory(prefix="north-trial-") as tmp:
        # Do this before importing the app. Never use a parent queue, domain or token.
        os.environ.clear()
        os.environ.update(
            HOME=tmp, USERPROFILE=tmp, TMPDIR=tmp, TEMP=tmp, TMP=tmp,
            FLASK_SKIP_DOTENV="1", NORTH_LOCAL_HTTP="1", NORTH_SAMPLE_ONLY="1",
            NORTH_BETA_INVITE_ONLY="0", NORTH_SESSION_SECRET=secrets.token_hex(32),
            DATABASE_URL=f"sqlite:///{tmp}/trial.sqlite3", NORTH_MAIL_MODE="mailersend",
            NORTH_MAIL_FROM=SENDER, MAILERSEND_API_TOKEN=secrets.token_hex(24),
        )
        check(Path(tmp))
    print("Offline trial passed. Verification, password reset and session revocation succeeded.")
    print("Two simulated requests. Zero emails sent.")


if __name__ == "__main__":
    main()
