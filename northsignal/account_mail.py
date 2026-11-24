"""Queue short-lived account codes. Hosted delivery is explicitly enabled."""

import base64
import hashlib
import hmac
import os
import smtplib
import ssl
import tempfile
import time
import uuid
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from pathlib import Path

import click
import requests
import sqlalchemy as sa
from flask import current_app

from .db import account_mail as mail, accounts, engine

LIFETIMES = {"verify": 24 * 3600, "reset": 20 * 60}


def single_mailbox(email):
    if not email or any(ord(ch) < 33 or ord(ch) == 127 for ch in email):
        return False
    try:
        address = Address(addr_spec=email)
    except (ValueError, MessageError):
        return False
    return bool(address.username and "." in address.domain and address.addr_spec == email)


def configured():
    cfg = current_app.config
    return bool(
        current_app.secret_key
        and (
            cfg["MAIL_MODE"] == "local"
            or (
                cfg["MAIL_MODE"] == "smtp"
                and cfg["SMTP_HOST"]
                and single_mailbox(cfg["MAIL_FROM"])
                and cfg["SMTP_SECURITY"] in {"starttls", "ssl"}
            )
            or (
                cfg["MAIL_MODE"] == "mailersend"
                and single_mailbox(cfg["MAIL_FROM"])
                and bool(cfg["MAILERSEND_API_TOKEN"])
            )
        )
    )


def queue(conn, email, purpose):
    if not single_mailbox(email):
        return
    now = int(time.time())
    target = sa.select(
        sa.literal(uuid.uuid4().hex),
        accounts.c.id,
        sa.literal(purpose),
        accounts.c.session_version,
        sa.literal(now + LIFETIMES[purpose]),
        sa.literal(now),
        sa.false(),
    ).where(accounts.c.email == email)
    if purpose == "verify":
        target = target.where(accounts.c.verified_at.is_(None))
    conn.execute(
        mail.insert().from_select(
            ["id", "account_id", "purpose", "session_version", "expires_at", "available_at", "sent"],
            target,
        )
    )


def code_for(job):
    # An idempotent retry produces the same code. A database dump contains no usable codes.
    data = f"north-mail-v1:{job['purpose']}:{job['account_id']}:{job['session_version']}:{job['id']}"
    digest = hmac.new(current_app.secret_key.encode(), data.encode(), hashlib.sha256).digest()
    return base64.b32encode(digest).decode("ascii")[:12]


def redeem(email, purpose, supplied, updates, *, account_id=None):
    code = supplied.strip().replace("-", "").upper()
    if len(code) != 12 or not code.isascii():
        return False
    now = int(time.time())
    where = accounts.c.email == email
    if account_id:
        where = sa.and_(where, accounts.c.id == account_id)
    # Serialize redemption with another submission for the same account on both backends.
    with engine().begin() as conn:
        account = (
            conn.execute(
                accounts.update()
                .where(where)
                .values(session_version=accounts.c.session_version)
                .returning(accounts.c.id, accounts.c.session_version)
            )
            .mappings()
            .first()
        )
        if not account:
            return False
        scope = mail.c.account_id == account["id"]
        relevant = sa.and_(
            scope,
            mail.c.purpose == purpose,
            mail.c.expires_at > now,
            mail.c.session_version == account["session_version"],
        )
        jobs = conn.execute(sa.select(mail).where(relevant)).mappings()
        if not any(hmac.compare_digest(code_for(job), code) for job in jobs):
            return False
        conn.execute(accounts.update().where(where).values(**updates))
        # Reset also invalidates outstanding verification codes and every earlier login.
        conn.execute(
            mail.delete().where(
                scope if purpose == "reset" else sa.and_(scope, mail.c.purpose == purpose)
            )
        )
        return True


def deliver_mailersend(msg, email):
    """Submit one account message; accepted is not proof of inbox delivery."""
    cfg = current_app.config
    # Fixed HTTPS endpoint; never forward a bearer token through redirects.
    try:
        response = requests.post(
            "https://api.mailersend.com/v1/email",
            headers={
                "Authorization": "Bearer " + cfg["MAILERSEND_API_TOKEN"],
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            json={
                "from": {"email": cfg["MAIL_FROM"], "name": "North Signal AI Analytics"},
                "to": [{"email": email}],
                "subject": str(msg["Subject"]),
                "text": msg.get_content(),
            },
            timeout=(5, 10),
            allow_redirects=False,
        )
    except requests.RequestException:
        # Do not expose provider response text, request headers or message contents.
        raise OSError("Account email API request failed.") from None
    # MailerSend may return 202 without an ID when all recipients are suppressed.
    # A paused message with an ID is already queued; do not submit it again.
    if response.status_code != 202 or not response.headers.get("x-message-id", "").strip():
        raise OSError("Account email API did not acknowledge a queued message.")


def deliver_message(job, email):
    cfg = current_app.config
    verify = job["purpose"] == "verify"
    msg = EmailMessage()
    msg["To"] = email
    msg["From"] = cfg["MAIL_FROM"] or "north-signal@localhost"
    msg["Subject"] = "Verify your North Signal email" if verify else "Reset your North Signal password"
    code = code_for(job)
    grouped = "-".join(code[i : i + 4] for i in range(0, 12, 4))
    action = (
        "Verify email on your Account page" if verify else "Enter a code on the password recovery page"
    )
    lifetime = "24 hours" if verify else "20 minutes"
    msg.set_content(
        f"Your North Signal code is {grouped}.\n\n{action}. "
        f"The code expires {lifetime} after it was requested. "
        "If you did not request it, you can ignore this message."
    )
    if cfg["MAIL_MODE"] == "local":
        directory = Path(cfg["MAIL_DIRECTORY"])
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
            temp.write(msg.as_bytes())
        os.replace(temp.name, directory / (job["id"] + ".eml"))
        return
    if cfg["MAIL_MODE"] == "mailersend":
        deliver_mailersend(msg, email)
        return
    tls = ssl.create_default_context()
    if cfg["SMTP_SECURITY"] == "ssl":
        client = smtplib.SMTP_SSL(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=8, context=tls)
    else:
        client = smtplib.SMTP(cfg["SMTP_HOST"], cfg["SMTP_PORT"], timeout=8)
    with client:
        if cfg["SMTP_SECURITY"] == "starttls":
            client.starttls(context=tls)
        if cfg["SMTP_USERNAME"]:
            client.login(cfg["SMTP_USERNAME"], cfg["SMTP_PASSWORD"])
        client.send_message(msg, to_addrs=[email])


def deliver_batch(limit=20):
    if not configured():
        raise ValueError("Account mail requires a configured delivery mode and signing key.")
    delivered = 0
    with engine().begin() as conn:
        conn.execute(mail.delete().where(mail.c.expires_at <= int(time.time())))
    for _ in range(limit):
        now = int(time.time())
        eligible = sa.and_(mail.c.sent.is_(False), mail.c.available_at <= now, mail.c.expires_at > now)
        first = sa.select(mail.c.id).where(eligible).order_by(mail.c.available_at, mail.c.id).limit(1)
        with engine().begin() as conn:
            job = (
                conn.execute(
                    mail.update()
                    .where(eligible, mail.c.id == first.scalar_subquery())
                    .values(available_at=now + 120)
                    .returning(mail)
                )
                .mappings()
                .first()
            )
            if not job:
                break
            email = conn.scalar(
                sa.select(accounts.c.email).where(
                    accounts.c.id == job["account_id"],
                    accounts.c.session_version == job["session_version"],
                )
            )
            if not email:
                conn.execute(mail.delete().where(mail.c.id == job["id"]))
                continue
        try:
            deliver_message(job, email)
        except (OSError, smtplib.SMTPException):
            current_app.logger.warning("Account mail delivery failed. A retry is scheduled.")
            continue
        with engine().begin() as conn:
            conn.execute(mail.update().where(mail.c.id == job["id"]).values(sent=True))
        delivered += 1
    return delivered


def install(app):
    @app.cli.command("deliver-account-mail")
    @click.option("--watch", is_flag=True, help="Poll for pending messages until interrupted.")
    def deliver(watch):
        """Deliver queued account messages with the configured transport."""
        if not configured():
            raise click.ClickException("Configure account mail before starting the worker.")
        while True:
            count = deliver_batch()
            if not watch:
                click.echo(f"Delivered {count} account messages.")
                return
            time.sleep(3)
