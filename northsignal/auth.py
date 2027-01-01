import hashlib
import hmac
import re
import secrets
import time
import uuid

import sqlalchemy as sa
from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.exceptions import HTTPException
from werkzeug.security import check_password_hash, generate_password_hash

from . import account_mail, identity, invitations
from .db import accounts, engine, reserve

pages = Blueprint("account", __name__)
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
# Equalize the password verification path for an unknown account.
DUMMY = generate_password_hash(secrets.token_urlsafe(32))


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(32)
    return session["csrf"]


def require_csrf():
    expected = session.get("csrf", "")
    supplied = request.form.get("csrf", "")
    if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
        abort(400, description="The form expired. Reload the page and try again.")


def is_premium():
    if not g.get("account"):
        return False
    return max(g.account["premium_until"], g.account["preview_until"]) > time.time()


def identity_scope(prefix, value):
    digest = hmac.new(current_app.secret_key.encode(), value.encode(), hashlib.sha256).hexdigest()
    return prefix + digest


def retry_email(address):
    # Never prefill a different address by truncating an oversized submission.
    return address if len(address) <= 254 else ""


def authenticate(mode):
    if not current_app.secret_key:
        return render_template(
            "notice.html",
            title="Accounts are offline",
            message=("The sample research workspace is open." if current_app.config["SAMPLE_ONLY"]
                     or current_app.config["BETA_INVITE_ONLY"] else
                     "Paper trading and the sample research workspace are open."),
        ), 503
    if request.method == "GET":
        return render_template("auth.html", mode=mode)
    require_csrf()
    submitted_email = request.form.get("email", "").strip()
    email = submitted_email.lower()
    password = request.form.get("password", "")

    def problem(message, status):
        return render_template("auth.html", mode=mode, error=message, email=retry_email(submitted_email)), status

    if not reserve(identity_scope("ip:", request.remote_addr or "local"), 30, 900):
        return problem("Too many attempts. Try again in 15 minutes.", 429)
    if len(email) > 254 or not EMAIL.fullmatch(email) or not 1 <= len(password) <= 128:
        return problem("Check your email and password.", 400)
    if mode == "register":
        version = 0
        if not account_mail.single_mailbox(email):
            return problem("Enter one valid email address.", 400)
        if len(password) < 12:
            return problem("Use at least 12 characters for your password.", 400)
        account_id = uuid.uuid4().hex
        try:
            with engine().begin() as conn:
                conn.execute(
                    accounts.insert().values(
                        id=account_id, email=email, password_hash=generate_password_hash(password)
                    )
                )
                if account_mail.configured():
                    account_mail.queue(conn, email, "verify")
        except sa.exc.IntegrityError:
            return problem("Unable to create this account. Try signing in.", 409)
    else:
        if not reserve(identity_scope("email:", email), 10, 900):
            return problem("Too many attempts. Try again in 15 minutes.", 429)
        with engine().connect() as conn:
            account = (
                conn.execute(sa.select(accounts).where(accounts.c.email == email)).mappings().first()
            )
        if (
            not check_password_hash(account["password_hash"] if account else DUMMY, password)
            or not account
        ):
            return problem("Check your email and password.", 401)
        account_id = account["id"]
        version = account["session_version"]
    session.clear()
    session.permanent = True
    session["account_id"] = account_id
    session["session_version"] = version
    return redirect(url_for("account.overview"), 303)


@pages.route("/register", methods=["GET", "POST"])
def register():
    return authenticate("register")


@pages.route("/login", methods=["GET", "POST"])
def login():
    return authenticate("login")


SIGNOUT_COOKIE = "north_signed_out"


@pages.post("/logout")
def logout():
    require_csrf()
    ended_bridge = "bridge_until" in session and identity.configured()
    session.clear()
    if not ended_bridge:
        return redirect(url_for("research.home"), 303)
    # A session that began with the Supabase sign-in ends both ways. The browser holds the
    # Supabase session, so leave a short-lived marker and go where the browser code can end it.
    # The marker holds no secret, and only this POST (with its CSRF token) can set it.
    response = redirect(url_for("dashboard"), 303)
    response.set_cookie(
        SIGNOUT_COOKIE, "1", max_age=120, path="/", httponly=False, samesite="Lax",
        secure=current_app.config["SESSION_COOKIE_SECURE"],
    )
    return response


def identity_request():
    if not identity.configured():
        abort(404)
    require_csrf()
    if not reserve(identity_scope("bridge:", request.remote_addr or "local"), 20, 900):
        abort(429, description="Too many identity attempts. Try again later.")
    return identity.verified_user(identity.bearer())


@pages.post("/account/identity/link")
def identity_link():
    subject, email, _ = identity_request()
    if not g.account or not reserve(identity_scope("link:", g.account["id"]), 5, 900):
        abort(403, description="Sign in again or try later.")
    identity.link_account(subject, email, request.form.get("password", ""))
    return "", 204


@pages.post("/account/identity/sign-in")
def identity_sign_in():
    subject, _, expiry = identity_request()
    identity.sign_in(subject, expiry)
    return "", 204


@pages.post("/account/identity/sign-up")
def identity_sign_up():
    subject, email, expiry = identity_request()
    if not reserve(identity_scope("signup:", email), 5, 900):
        abort(429, description="Too many attempts. Try again later.")
    identity.sign_up(subject, email, expiry)
    return "", 204


@pages.post("/account/identity/unlink")
def identity_unlink():
    if not identity.configured():
        abort(404)
    require_csrf()
    try:
        if not reserve(identity_scope("unlink:", g.account["id"]), 5, 900):
            abort(429, description="Too many attempts. Try again in 15 minutes.")
        identity.unlink_account(request.form.get("password", ""))
    except HTTPException as error:
        return render_template("account.html", message=error.description), error.code
    return redirect(url_for("account.overview", unlinked=1), 303)


@pages.post("/account/identity/refresh")
def identity_refresh():
    if not identity.configured():
        abort(404)
    require_csrf()
    if "bridge_until" not in session:
        abort(403, description="Open your research account from the paper page first.")
    if not reserve(identity_scope("refresh:", g.account["id"]), 30, 900):
        abort(429, description="Too many refreshes. Try again later.")
    try:
        subject, _, expiry = identity.verified_user(identity.bearer())
    except HTTPException as error:
        if error.code == 401:  # the provider no longer accepts this sign-in
            session.clear()
        raise
    identity.refresh(subject, expiry)
    return "", 204


@pages.get("/account")
def overview():
    if not g.account:
        return redirect(url_for("account.login"))
    message = "Linked sign-in removed." if request.args.get("unlinked") == "1" else None
    return render_template("account.html", message=message)


def mail_available():
    if not account_mail.configured():
        abort(503, description="Account email is temporarily unavailable.")


def allow_code_attempt(action, email, per_email):
    # Bound both dimensions before looking up an account. Limits apply to unknown addresses too.
    peer = request.remote_addr or "local"
    return reserve(identity_scope(action + "i:", peer), 30, 900) and reserve(
        identity_scope(action + "e:", email), per_email, 900
    )


@pages.post("/account/beta")
def accept_beta():
    """Change only beta membership. Account verification and plan access are separate."""
    require_csrf()

    def problem(text, status):
        return render_template("account.html", beta_error=text), status

    unavailable = "We couldn’t check your invitation. Try again shortly."
    if g.beta_unavailable:
        return problem(unavailable, 503)
    try:
        if not allow_code_attempt("beta", g.account["email"], 10):
            return problem("Too many attempts. Try again in 15 minutes.", 429)
        if not invitations.redeem(g.account, request.form.get("code", "")):
            return problem("This invitation couldn’t be accepted. Check the code and the email you used, "
                           "or ask for a new invitation.", 400)
    except sa.exc.SQLAlchemyError:
        return problem(unavailable, 503)
    return redirect(url_for("account.overview", _anchor="private-beta"), 303)


@pages.post("/account/email/resend")
def resend():
    if not g.account:
        return redirect(url_for("account.login"), 303)
    require_csrf()
    mail_available()
    if not g.account["verified_at"]:
        if not allow_code_attempt("resend", g.account["email"], 3):
            return render_template(
                "account.html", message="Try requesting another code in 15 minutes."
            ), 429
        with engine().begin() as conn:
            account_mail.queue(conn, g.account["email"], "verify")
    return render_template("account.html", message="Check your inbox for a verification code.")


@pages.post("/account/email/verify")
def verify():
    if not g.account:
        return redirect(url_for("account.login"), 303)
    require_csrf()
    mail_available()
    if g.account["verified_at"]:
        return redirect(url_for("account.overview"), 303)
    if not allow_code_attempt("verify", g.account["email"], 10):
        return render_template(
            "account.html", message="Too many attempts. Try again in 15 minutes."
        ), 429
    if not account_mail.redeem(
        g.account["email"],
        "verify",
        request.form.get("code", ""),
        {"verified_at": int(time.time())},
        account_id=g.account["id"],
    ):
        return render_template("account.html", message="The code is invalid or expired."), 400
    return redirect(url_for("account.overview"), 303)


@pages.route("/forgot-password", methods=["GET", "POST"])
def forgot():
    mail_available()
    if request.method == "GET":
        return render_template("recovery.html", stage="request")
    require_csrf()
    email = request.form.get("email", "").strip().lower()
    if len(email) <= 254 and EMAIL.fullmatch(email) and allow_code_attempt("recover", email, 3):
        with engine().begin() as conn:
            account_mail.queue(conn, email, "reset")
    # The same response and asynchronous delivery path for known, missing and throttled addresses.
    return render_template("recovery.html", stage="reset", email=retry_email(email), requested=True)


@pages.route("/reset-password", methods=["GET", "POST"])
def reset():
    mail_available()
    if request.method == "GET":
        return render_template("recovery.html", stage="reset")
    require_csrf()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    if len(email) > 254 or not EMAIL.fullmatch(email):
        return render_template(
            "recovery.html", stage="reset", email=retry_email(email), error="Check your email and code."
        ), 400
    if not allow_code_attempt("reset", email, 10):
        return render_template(
            "recovery.html",
            stage="reset",
            email=email,
            error="Too many attempts. Try again in 15 minutes.",
        ), 429
    if not 12 <= len(password) <= 128:
        return render_template(
            "recovery.html",
            stage="reset",
            email=email,
            error="Use 12 to 128 characters for your new password.",
        ), 400
    updates = {
        "password_hash": generate_password_hash(password),
        "verified_at": int(time.time()),
        "session_version": accounts.c.session_version + 1,
    }
    if not account_mail.redeem(email, "reset", request.form.get("code", ""), updates):
        return render_template(
            "recovery.html",
            stage="reset",
            email=email,
            error="The email or code is invalid, or the code has expired.",
        ), 400
    session.clear()
    return render_template("recovery.html", stage="done")
