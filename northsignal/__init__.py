"""Install the research platform alongside the original paper routes."""

import os
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import click
import sqlalchemy as sa
from flask import abort, g, render_template, request, session
from sqlalchemy.engine import make_url

from . import access, account_mail, auth, billing, identity, intake, invitations, research, private_db, proxy
from .db import accounts, migrate

# The private beta stays out of search results until the market-data license and launch are settled.
ROBOTS = "noindex, nofollow"


def access_flag(name):
    value = os.getenv(name, "0").strip()
    if value not in {"0", "1"}:
        raise ValueError(f"{name} must be 0 or 1.")
    return value == "1"


def install(app):
    directory = Path(app.instance_path)
    schema = os.getenv("NORTH_DB_SCHEMA", "")
    if schema not in ("", private_db.SCHEMA):
        raise private_db.BoundaryError("Unsupported private database schema.")
    if schema and not os.getenv("DATABASE_URL"):
        raise private_db.BoundaryError("Private storage requires an explicit database URL.")
    database = os.environ.get("DATABASE_URL") or f"sqlite:///{directory / 'north-signal.sqlite3'}"
    url = make_url(database)
    if url.drivername in {"postgres", "postgresql"}:
        url = url.set(drivername="postgresql+psycopg")
    if url.get_backend_name() not in {"sqlite", "postgresql"}:
        raise ValueError("Use a SQLite or PostgreSQL DATABASE_URL.")
    secret = os.environ.get("NORTH_SESSION_SECRET", "")
    cents = int(os.environ.get("PREMIUM_MONTHLY_CENTS", "1299"))
    if not 1 <= cents <= 999999:
        raise ValueError("PREMIUM_MONTHLY_CENTS must be between 1 and 999999.")
    app.config.update(
        SAMPLE_ONLY=access_flag("NORTH_SAMPLE_ONLY"),
        BETA_INVITE_ONLY=access_flag("NORTH_BETA_INVITE_ONLY"),
        SECRET_KEY=secret if len(secret) >= 32 else None,
        SESSION_COOKIE_NAME="north_session",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=os.getenv("NORTH_LOCAL_HTTP") != "1",
        SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False,
        MAX_CONTENT_LENGTH=128 * 1024,
        PREMIUM_MONTHLY_CENTS=cents,
        BILLING_TEST_ENABLED=os.getenv("NORTH_STRIPE_TEST") == "1",
        AI_ENABLED=os.getenv("NORTH_AI_ENABLED") == "1",
        IDENTITY_BRIDGE=os.getenv("NORTH_IDENTITY_BRIDGE") == "1",
        IDENTITY_APPLE=os.getenv("NORTH_IDENTITY_APPLE") == "1",
        IDENTITY_URL=os.getenv("SUPABASE_URL", "").rstrip("/"),
        IDENTITY_KEY=os.getenv("SUPABASE_PUBLISHABLE_KEY", ""),
        MAIL_MODE=os.getenv("NORTH_MAIL_MODE", "off"),
        MAIL_DIRECTORY=directory / "mailbox",
        MAIL_FROM=os.getenv("NORTH_MAIL_FROM", ""),
        MAILERSEND_API_TOKEN=os.getenv("MAILERSEND_API_TOKEN", "").strip(),
        SMTP_HOST=os.getenv("NORTH_SMTP_HOST", ""),
        SMTP_SECURITY=os.getenv("NORTH_SMTP_SECURITY", "starttls"),
        SMTP_PORT=int(os.getenv("NORTH_SMTP_PORT", "587")),
        SMTP_USERNAME=os.getenv("NORTH_SMTP_USERNAME", ""),
        SMTP_PASSWORD=os.getenv("NORTH_SMTP_PASSWORD", ""),
        PUBLIC_ORIGIN=os.getenv("NORTH_PUBLIC_ORIGIN", ""),
        STRIPE_KEY=os.getenv("STRIPE_TEST_SECRET_KEY", ""),
        STRIPE_SIGNING_SECRET=os.getenv("STRIPE_TEST_WEBHOOK_SECRET", ""),
        STRIPE_PRICE=os.getenv("STRIPE_TEST_PRICE_ID", ""),
        STRIPE_PREVIOUS_PRICES=tuple(
            filter(
                None, (v.strip() for v in os.getenv("STRIPE_TEST_PREVIOUS_PRICE_IDS", "").split(","))
            )
        ),
        OPENAI_KEY=os.getenv("OPENAI_API_KEY", ""),
        OPENAI_MODEL=os.getenv("OPENAI_MODEL", ""),
    )
    engine = (private_db.private_engine(database, allow_pre_beta=not app.config["BETA_INVITE_ONLY"]) if schema else
              sa.create_engine(url, pool_pre_ping=True, hide_parameters=True))
    app.extensions["north_db"] = engine
    account_mail.install(app)
    invitations.install(app)
    proxy.install(app, os.environ.get("NORTH_TRUSTED_PROXY_HOPS", ""))
    for blueprint in (auth.pages, billing.pages, research.pages, intake.pages):
        app.register_blueprint(blueprint)

    @app.before_request
    def load_account():
        g.account = None
        g.beta_accepted = False
        g.beta_unavailable = False
        # Every page knows who is signed in, except endpoints that never use the session.
        if (
            request.endpoint is not None
            and request.endpoint not in access.SESSIONLESS
            and app.secret_key
            and session.get("account_id")
        ):
            if not identity.bridge_session_valid():
                session.clear()
                return
            with app.extensions["north_db"].connect() as conn:
                g.account = (
                    conn.execute(
                        sa.select(accounts).where(
                            accounts.c.id == session["account_id"],
                            accounts.c.session_version == session.get("session_version", 0),
                        )
                    )
                    .mappings()
                    .first()
                )

            if not g.account:
                session.clear()
            elif (
                "bridge_until" in session
                and request.blueprint in {"account", "billing", "research"}
                and request.method not in {"GET", "HEAD", "OPTIONS"}
            ):
                if request.endpoint not in {
                    "account.logout", "account.login", "account.identity_sign_in", "account.identity_refresh",
                }:
                    abort(403, description="Sign in with your North Signal password for this action.")
            if app.config["BETA_INVITE_ONLY"] and g.account and g.account["verified_at"]:
                # Never cache access in a cookie. The next request must see a revocation.
                try:
                    g.beta_accepted = invitations.admitted(g.account)
                except sa.exc.SQLAlchemyError:
                    # A missing invitations table must never enable the simulator.
                    g.beta_unavailable = True

    # Runs after load_account, so the gate sees the signed-in account.
    access.install(app)

    def absolute_url(path):
        """Full address for link previews. Hosted pages are served over HTTPS."""
        origin = app.config["PUBLIC_ORIGIN"].rstrip("/")
        if not origin:
            scheme = "https" if app.config["SESSION_COOKIE_SECURE"] else "http"
            origin = f"{scheme}://{request.host}"
        return origin + path

    @app.context_processor
    def platform_context():
        return dict(
            absolute_url=absolute_url,
            sample_only=app.config["SAMPLE_ONLY"],
            invite_only=app.config["BETA_INVITE_ONLY"],
            beta_accepted=g.get("beta_accepted", False),
            market_open=access.market_open(),
            monthly=f"${Decimal(cents) / 100:,.2f}",
            csrf=auth.csrf_token,
            mail_enabled=account_mail.configured(),
            identity_enabled=identity.configured(),
            identity_linked=identity.is_linked,
            signed_in=bool(g.account),
            premium=auth.is_premium(),
            billing_enabled=billing.ready(),
            ai_enabled=bool(
                app.config["AI_ENABLED"] and app.config["OPENAI_KEY"] and app.config["OPENAI_MODEL"]
            ),
        )

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Robots-Tag"] = ROBOTS
        if response.mimetype == "text/html":
            response.headers["Cache-Control"] = "private, no-store"
        if request.blueprint in {"account", "billing", "research", "intake"}:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'; "
                "form-action 'self' https://checkout.stripe.com https://billing.stripe.com"
            )
        return response

    @app.errorhandler(404)
    def not_found(error):
        # One page for every missing address, including switched-off features, so none stands out.
        g.setdefault("account", None)
        return render_template("not_found.html"), 404

    @app.errorhandler(sa.exc.OperationalError)
    def unavailable(error):
        # Do not expose connection URLs, email addresses, or SQL statements.
        return render_template(
            "notice.html",
            title="Accounts temporarily unavailable",
            message=("Try again shortly." if not access.market_open() else
                     "Try again shortly. You can still open the public simulator."),
        ), 503

    @app.cli.command("db-upgrade")
    def upgrade():
        """Apply versioned schema changes to the configured account database."""
        if url.get_backend_name() == "sqlite" and url.database == str(
            directory / "north-signal.sqlite3"
        ):
            directory.mkdir(exist_ok=True, mode=0o700)
        if schema:
            migration = private_db.migration_engine(database, os.getenv("NORTH_MIGRATION_DATABASE_URL", ""))
            try:
                migrate(migration, private=True)
            except Exception:
                raise click.ClickException("Private migration failed; inspect approved database metadata without logging credentials.") from None
            finally:
                migration.dispose()
        else:
            migrate(engine)
        click.echo("Account database is at the current revision.")
