"""Opt-in, staged Supabase identity bridge. Never auto-link or store provider tokens."""
import base64
import json
import re
import secrets
import time
import uuid

import requests
import sqlalchemy as sa
from flask import abort, current_app, g, request, session
from werkzeug.security import check_password_hash, generate_password_hash

from .account_mail import single_mailbox
from .db import accounts, engine, identity_links

PROJECT = re.compile(r"https://[a-z0-9]{20}\.supabase\.co")
SESSION_SECONDS = 300
# A bridge session can be refreshed, but never past this age. Then the user signs in again.
MAX_SESSION_SECONDS = 8 * 3600


def configured():
    cfg = current_app.config
    return bool(
        current_app.secret_key
        and cfg.get("IDENTITY_BRIDGE")
        and PROJECT.fullmatch(cfg.get("IDENTITY_URL", ""))
        and cfg.get("IDENTITY_KEY", "").startswith("sb_publishable_")
    )


def issuer():
    return current_app.config["IDENTITY_URL"] + "/auth/v1"


def verified_user(token):
    """Verify with the configured Auth server before using any JWT claims."""
    if not configured() or not isinstance(token, str) or not 1 <= len(token) <= 8192:
        abort(401, description="Sign in again to continue.")
    if not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token):
        abort(401, description="Sign in again to continue.")
    try:
        response = requests.get(
            issuer() + "/user",
            headers={"apikey": current_app.config["IDENTITY_KEY"], "Authorization": "Bearer " + token},
            timeout=(3, 5), allow_redirects=False,
        )
        if response.status_code in (401, 403):
            abort(401, description="Sign in again to continue.")
        if response.status_code != 200:
            abort(503, description="Identity verification is temporarily unavailable.")
        user = response.json()
    except (requests.RequestException, ValueError):
        abort(503, description="Identity verification is temporarily unavailable.")
    # Only interpret expiry/issuer/subject after the exact token was accepted remotely.
    try:
        part = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        subject = str(uuid.UUID(user["id"]))
        expiry = claims["exp"]
        email = user["email"]
        valid = (
            claims["iss"] == issuer() and claims["sub"] == subject
            and claims["aud"] == "authenticated" and claims["role"] == "authenticated"
            and type(expiry) is int and expiry > time.time()
            and user.get("role") == "authenticated" and user.get("is_anonymous") is False
            and bool(user.get("email_confirmed_at"))
            and isinstance(email, str) and 1 <= len(email) <= 254
            and single_mailbox(email) and len(email.lower()) <= 254
            and single_mailbox(email.lower())
        )
    except (KeyError, TypeError, ValueError, AttributeError, UnicodeError):
        valid = False
    if not valid:
        abort(401, description="A verified, non-anonymous identity is required.")
    return subject, email.lower(), expiry


def bearer():
    value = request.headers.get("Authorization", "")
    return value[7:] if value.startswith("Bearer ") else ""


def link_account(subject, email, password):
    # Existing local sign-in AND password proof are required. Never link by email alone.
    if not g.account or not g.account["verified_at"] or "bridge_until" in session:
        abort(403, description="Sign in with your verified North Signal password first.")
    if not 1 <= len(password) <= 128:
        abort(403, description="Account verification failed.")
    try:
        with engine().begin() as conn:
            account = conn.execute(sa.select(accounts).where(
                accounts.c.id == g.account["id"],
                accounts.c.session_version == session.get("session_version", 0),
            ).with_for_update()).mappings().first()
            if (not account or not account["verified_at"] or account["email"] != email
                    or not check_password_hash(account["password_hash"], password)):
                abort(403, description="Account verification failed.")
            existing = conn.execute(sa.select(identity_links).where(
                identity_links.c.account_id == account["id"]
            )).mappings().first()
            if existing:
                if existing["issuer"] == issuer() and existing["subject"] == subject:
                    return
                abort(409, description="This account already has a linked identity.")
            conn.execute(identity_links.insert().values(
                account_id=account["id"], issuer=issuer(), subject=subject,
            ))
    except sa.exc.IntegrityError:
        abort(409, description="This identity is already linked or changed concurrently.")


def unusable_hash():
    """A password hash for a secret nobody ever sees, so password sign-in cannot succeed."""
    return generate_password_hash(secrets.token_urlsafe(48))


def sign_up(subject, email, expiry):
    """Create, or reclaim, the account for a verified provider email, link it and sign in.

    The provider has confirmed the mailbox, so the new account starts verified. An existing
    account on that email is only taken over when it is unverified, unlinked and has no
    payment trail: whoever registered it first never proved the mailbox, and must not keep
    a password into it. Anything else is left exactly as it is.
    """
    if g.account:
        abort(409, description="Sign out of North Signal first.")
    with engine().connect() as conn:
        already = conn.scalar(sa.select(identity_links.c.account_id).where(
            identity_links.c.issuer == issuer(), identity_links.c.subject == subject,
        ))
    if already:
        return sign_in(subject, expiry)
    try:
        with engine().begin() as conn:
            account = conn.execute(sa.select(accounts).where(
                accounts.c.email == email
            ).with_for_update()).mappings().first()
            if account is None:
                account_id = uuid.uuid4().hex
                conn.execute(accounts.insert().values(
                    id=account_id, email=email, password_hash=unusable_hash(),
                    verified_at=int(time.time()),
                ))
            else:
                account_id = account["id"]
                linked = conn.scalar(sa.select(identity_links.c.account_id).where(
                    identity_links.c.account_id == account_id
                ))
                if (account["verified_at"] or linked or account["stripe_customer"]
                        or account["checkout_session"] or account["premium_until"]):
                    abort(409, description="An account already exists for this email. "
                          "Sign in with its password, then link your identity.")
                # The new session version ends the first registrant's sessions and any
                # emailed code they requested.
                conn.execute(accounts.update().where(
                    accounts.c.id == account_id,
                    accounts.c.session_version == account["session_version"],
                ).values(
                    password_hash=unusable_hash(), verified_at=int(time.time()),
                    session_version=accounts.c.session_version + 1,
                ))
            conn.execute(identity_links.insert().values(
                account_id=account_id, issuer=issuer(), subject=subject,
            ))
    except sa.exc.IntegrityError:
        abort(409, description="This identity is already linked or changed concurrently.")
    sign_in(subject, expiry)


def unlink_account(password):
    """Remove the provider link after a fresh password check.

    Every request from a linked session checks the link row, so those sessions end at once.
    """
    if not g.account or "bridge_until" in session:
        abort(403, description="Sign in with your North Signal password first.")
    if not 1 <= len(password) <= 128:
        abort(403, description="Account verification failed.")
    with engine().begin() as conn:
        account = conn.execute(sa.select(accounts).where(
            accounts.c.id == g.account["id"],
            accounts.c.session_version == session.get("session_version", 0),
        ).with_for_update()).mappings().first()
        if not account or not check_password_hash(account["password_hash"], password):
            abort(403, description="Account verification failed.")
        removed = conn.execute(
            identity_links.delete().where(identity_links.c.account_id == account["id"])
        ).rowcount
        if not removed:
            abort(409, description="This account has no linked sign-in.")


def is_linked():
    if not g.get("account"):
        return False
    with engine().connect() as conn:
        return conn.scalar(sa.select(identity_links.c.account_id).where(
            identity_links.c.account_id == g.account["id"]
        )) is not None


def sign_in(subject, expiry):
    with engine().connect() as conn:
        account = conn.execute(sa.select(accounts).join(
            identity_links, accounts.c.id == identity_links.c.account_id
        ).where(identity_links.c.issuer == issuer(), identity_links.c.subject == subject)).mappings().first()
    if not account or not account["verified_at"]:
        abort(403, description="Link your verified North Signal account first.")
    if g.account and g.account["id"] != account["id"]:
        abort(409, description="Sign out of the other North Signal account first.")
    until = min(expiry, int(time.time()) + SESSION_SECONDS)
    if until <= time.time():
        abort(401, description="Sign in again to continue.")
    session.clear()
    session.permanent = True
    session["account_id"] = account["id"]
    session["session_version"] = account["session_version"]
    session["bridge_subject"] = subject
    session["bridge_issuer"] = issuer()
    session["bridge_until"] = until
    session["bridge_started"] = int(time.time())


def refresh(subject, expiry):
    """Extend a live bridge session after the provider re-accepted a fresh token.

    The caller has verified the token with the Auth server, so a revoked provider session
    never reaches here. Only the same subject and issuer may extend, and never past
    MAX_SESSION_SECONDS after the original sign-in.
    """
    now = int(time.time())
    started = session.get("bridge_started")
    if (
        "bridge_until" not in session
        or session.get("bridge_subject") != subject
        or session.get("bridge_issuer") != issuer()
    ):
        abort(403, description="Open your research account from the paper page first.")
    if not isinstance(started, int) or now - started >= MAX_SESSION_SECONDS:
        session.clear()
        abort(401, description="Sign in again to continue.")
    until = min(expiry, now + SESSION_SECONDS, started + MAX_SESSION_SECONDS)
    if until <= now:
        session.clear()
        abort(401, description="Sign in again to continue.")
    session["bridge_until"] = until


def bridge_session_valid():
    if "bridge_until" not in session:
        return True
    if not configured() or session.get("bridge_issuer") != issuer() or session["bridge_until"] <= time.time():
        return False
    with engine().connect() as conn:
        return conn.scalar(sa.select(identity_links.c.account_id).where(
            identity_links.c.account_id == session.get("account_id"),
            identity_links.c.issuer == issuer(),
            identity_links.c.subject == session.get("bridge_subject"),
        )) is not None
