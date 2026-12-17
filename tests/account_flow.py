"""Exercise the same account forms with each isolated mail transport."""

import re
import secrets

ADDRESS = "worker@example.invalid"


def extract_code(body):
    codes = re.findall(r"\b[A-Z2-7]{4}(?:-[A-Z2-7]{4}){2}\b", body)
    assert len(codes) == 1, "Expected one account code"
    return codes[0]


def post(client, path, **fields):
    with client.session_transaction() as session:
        fields["csrf"] = session["csrf"]
    return client.post(path, data=fields)


def register(app):
    member = app.test_client()
    assert member.get("/register").status_code == 200
    password = secrets.token_urlsafe(24)
    assert post(member, "/register", email=ADDRESS, password=password).status_code == 303
    assert b"Verification code" in member.get("/account").data
    return member, password


def verify_and_recover(app, member, receive):
    verification = receive("Verify your North Signal email")
    assert post(member, "/account/email/verify", code=verification).status_code == 303
    assert b"Email verified." in member.get("/account").data
    assert b"Paper trading is paused" in member.get("/paper").data

    # A second session asks for a reset after the first delivery has been redeemed.
    recovery = app.test_client()
    assert recovery.get("/forgot-password").status_code == 200
    assert post(recovery, "/forgot-password", email=ADDRESS).status_code == 200
    reset = receive("Reset your North Signal password")
    assert reset != verification
    new_password = secrets.token_urlsafe(24)
    changed = post(recovery, "/reset-password", email=ADDRESS, code=reset, password=new_password)
    assert changed.status_code == 200 and b"Password changed" in changed.data
    expired = member.get("/account")
    assert expired.status_code == 302 and expired.location == "/login"
    with member.session_transaction() as session:
        assert "account_id" not in session
    assert recovery.get("/login").status_code == 200
    assert post(recovery, "/login", email=ADDRESS, password=new_password).status_code == 303
    assert recovery.get("/account").status_code == 200
    assert b"Paper trading is paused" in recovery.get("/paper").data
    return verification, reset, new_password
