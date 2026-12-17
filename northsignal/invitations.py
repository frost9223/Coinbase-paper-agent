"""Private-beta invitations. Only the issuing CLI sees the original code."""

import hmac
import secrets
import time
from collections.abc import Mapping

import click
import sqlalchemy as sa
from flask import current_app
from flask.cli import AppGroup
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .account_mail import single_mailbox
from .db import accounts, beta_invitations as invites, engine

# 24 symbols from a 32-character alphabet give 120 random bits. Omit 0, 1, I and O.
ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_LENGTH = 24


class InvitationError(ValueError):
    """An owner-facing error that never contains a code or address."""


def _email(email):
    if current_app.config.get("BETA_INVITE_ONLY") is not True or not current_app.secret_key:
        raise InvitationError("Enable invitation-only access and configure the session secret first.")
    address = email.strip().lower() if isinstance(email, str) else ""
    if len(address) > 254 or not single_mailbox(address):
        raise InvitationError("Enter one valid email address.")
    return address


def _digest(kind, value):
    secret = current_app.secret_key
    if isinstance(secret, str):
        secret = secret.encode()
    return hmac.digest(secret, f"north-beta-v1:{kind}:{value}".encode(), "sha256").hex()


def issue(email, days=7):
    """Create or replace an unclaimed or revoked invitation without granting access."""
    target = _digest("email", _email(email))
    if type(days) is not int or not 1 <= days <= 30:
        raise InvitationError("Choose a claim period of 1 to 30 days.")
    code = "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))
    now = int(time.time())
    values = dict(
        code_digest=_digest("code", code), issued_at=now, expires_at=now + days * 86400,
        account_id=None, accepted_at=None, revoked_at=None,
    )
    db = engine()
    insert = pg_insert if db.dialect.name == "postgresql" else sqlite_insert
    stmt = insert(invites).values(email_digest=target, **values).on_conflict_do_update(
        index_elements=[invites.c.email_digest],
        set_=values,
        where=sa.or_(invites.c.account_id.is_(None), invites.c.revoked_at.is_not(None)),
    )
    with db.begin() as conn:
        if not conn.scalar(stmt.returning(invites.c.email_digest)):
            raise InvitationError("Access is already active. Revoke it before issuing another code.")
    return "-".join(code[i:i + 4] for i in range(0, CODE_LENGTH, 4))


def revoke(email):
    target = _digest("email", _email(email))
    with engine().begin() as conn:
        return bool(conn.scalar(
            invites.update()
            .where(invites.c.email_digest == target, invites.c.revoked_at.is_(None))
            .values(revoked_at=int(time.time()), code_digest=None)
            .returning(invites.c.email_digest)
        ))


def status(email):
    target = _digest("email", _email(email))
    with engine().connect() as conn:
        row = conn.execute(sa.select(invites).where(invites.c.email_digest == target)).first()
    if not row:
        return "missing"
    if row.revoked_at is not None:
        return "revoked"
    if row.account_id is not None:
        return "active"
    return "expired" if row.expires_at <= time.time() else "pending"


def _account_match(account):
    """Bind both the invitation and the current verified account to the same address."""
    if not isinstance(account, Mapping) or not account.get("verified_at"):
        return None
    account_id = account.get("id")
    if not isinstance(account_id, str) or not 1 <= len(account_id) <= 32:
        return None
    try:
        email = _email(account.get("email"))
    except InvitationError:
        return None
    return sa.and_(
        invites.c.email_digest == _digest("email", email),
        invites.c.revoked_at.is_(None),
        sa.exists().where(accounts.c.id == account_id, accounts.c.email == email,
                          accounts.c.verified_at > 0),
    )


def redeem(account, code):
    """Only the first matching submission can consume a code before its deadline."""
    match = _account_match(account)
    if match is None or not isinstance(code, str) or len(code) > 64 or not code.isascii():
        return False
    token = code.strip().replace("-", "").replace(" ", "").upper()
    if len(token) != CODE_LENGTH or any(ch not in ALPHABET for ch in token):
        return False
    now = int(time.time())
    with engine().begin() as conn:
        target = conn.scalar(
            invites.update()
            .where(match, invites.c.code_digest == _digest("code", token),
                   invites.c.expires_at > now, invites.c.account_id.is_(None),
                   invites.c.accepted_at.is_(None))
            .values(accepted_at=now, code_digest=None)
            .returning(invites.c.email_digest)
        )
        if not target:
            return False
        # A rotated secret changes the address digest. Release an obsolete binding
        # only after the same verified account successfully claims a fresh code.
        conn.execute(invites.update().where(invites.c.account_id == account["id"])
                     .values(account_id=None, revoked_at=now))
        conn.execute(invites.update().where(invites.c.email_digest == target)
                     .values(account_id=account["id"]))
    return True


def admitted(account):
    """Re-check revocation on each request. Expiry only limits unclaimed codes."""
    match = _account_match(account)
    if match is None:
        return False
    with engine().connect() as conn:
        return bool(conn.scalar(
            sa.select(invites.c.account_id).where(
                match, invites.c.account_id == account["id"], invites.c.accepted_at.is_not(None)
            )
        ))


def _run(operation, **kwargs):
    email = click.prompt("Email", hide_input=True)
    try:
        return operation(email, **kwargs)
    except InvitationError as error:
        raise click.ClickException(str(error)) from None
    except sa.exc.SQLAlchemyError:
        raise click.ClickException("Invitation storage is unavailable. Check the account database.") from None


class _BetaCLI(AppGroup):
    def invoke(self, ctx):
        # Click usually repeats unexpected arguments, including an accidentally pasted email.
        try:
            return super().invoke(ctx)
        except click.UsageError:
            raise click.UsageError(
                "Use issue [--days 1-30], status or revoke. Enter the email only when prompted.", ctx
            ) from None


def install(app):
    @app.cli.group("beta", cls=_BetaCLI)
    def beta():
        """Manage private-beta access by email."""

    @beta.command("issue")
    @click.option("--days", type=click.IntRange(1, 30), default=7, show_default=True,
                  help="Number of days to claim the invitation.")
    def issue_command(days):
        """Show a new code once. No email is sent."""
        code = _run(issue, days=days)
        click.echo("One-time invitation code (keep private)")
        click.echo(code)

    @beta.command("status")
    def status_command():
        """Check whether an invitation has been claimed."""
        click.echo(_run(status))

    @beta.command("revoke")
    def revoke_command():
        """Cancel a code or end access immediately."""
        click.echo("Invitation revoked." if _run(revoke) else "No invitation to revoke.")
