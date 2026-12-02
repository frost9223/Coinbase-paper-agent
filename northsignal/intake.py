"""Early-access sign-ups and tester feedback, saved to Supabase.

Both forms post to this server, never straight from the browser. The server checks
the fields, limits each client address to a few submissions per ten minutes, and
sends one insert to Supabase's REST API with the publishable key that /paper
already uses. Supabase's row-level rules let that key add rows and nothing else:
it can't read, change or delete them (see the waitlist/feedback migration in
supabase/migrations). The owner reads the rows in the Supabase dashboard.

Neither form reads or sets the session cookie or touches the account database, so
both keep working when accounts are offline. Supabase response bodies are never
logged or shown: they can echo what was submitted.
"""
import os
import re
import threading
import time
from urllib.parse import urlsplit

import requests
from flask import Blueprint, abort, current_app, redirect, render_template, request, url_for

from .account_mail import single_mailbox

pages = Blueprint("intake", __name__)

PLANS = ("unsure", "free", "premium")
# Where each waitlist form lives, so the answer lands back on the same page.
SOURCES = {"home": "research.home", "pricing": "research.pricing"}
TOPICS = (
    ("paper", "Paper trading"),
    ("backtest", "Historical backtest"),
    ("analytics", "AI analytics"),
    ("strategy-lab", "Strategy Lab"),
    ("home", "Home page"),
    ("pricing", "Pricing"),
    ("other", "Something else"),
)
TOPIC_KEYS = {key for key, _ in TOPICS}
RATINGS = ("1", "2", "3", "4", "5")
MESSAGE_LIMIT = 2000
WAITLIST_MESSAGES = {
    "invalid": "Enter one valid email address.",
    "busy": "Lots of sign-ups right now. Try again in a few minutes.",
    "offline": "The early-access list is offline right now. Try again later.",
}
# Same shape the database checks (see the migration), so a row we send is never refused.
EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
LIMIT, WINDOW = 5, 600  # submissions per client address per ten minutes, per form

_lock = threading.Lock()
_recent = {}


def valid_email(email):
    return (
        email.isascii() and len(email) <= 254 and EMAIL.fullmatch(email) is not None
        and single_mailbox(email)
    )


def same_origin():
    """A form post must come from this site's own pages."""
    source = request.headers.get("Origin") or request.headers.get("Referer") or ""
    return bool(source) and urlsplit(source).netloc == request.host


def allow(kind):
    """Fixed number of submissions per client address and form, kept in memory."""
    now = time.monotonic()
    key = (kind, request.remote_addr or "local")
    with _lock:
        recent = [stamp for stamp in _recent.get(key, ()) if now - stamp < WINDOW]
        allowed = len(recent) < LIMIT
        if allowed:
            recent.append(now)
        _recent[key] = recent
        if len(_recent) > 10000:
            for stale in [k for k, stamps in _recent.items() if not stamps or now - stamps[-1] >= WINDOW]:
                del _recent[stale]
    return allowed


def reset_limits():
    with _lock:
        _recent.clear()


def store(table, row):
    """Insert one row. Returns "saved", "duplicate", "busy" or "offline"."""
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    if not (url.startswith("https://") and key.startswith("sb_publishable_")):
        return "offline"
    try:
        response = requests.post(
            f"{url}/rest/v1/{table}",
            json=row,
            headers={"apikey": key, "Content-Type": "application/json", "Prefer": "return=minimal"},
            timeout=(3, 8),
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        current_app.logger.warning("Supabase %s insert failed: %s", table, type(exc).__name__)
        return "offline"
    if response.status_code in (200, 201, 204):
        return "saved"
    if response.status_code == 409:
        return "duplicate"  # this email is already on the list
    if response.status_code == 429:
        return "busy"  # the database's per-minute guard
    current_app.logger.warning("Supabase %s insert failed: HTTP %s", table, response.status_code)
    return "offline"


@pages.post("/waitlist")
def waitlist():
    source = request.form.get("source", "")
    target = SOURCES.get(source, "research.home")

    def answer(code):
        return redirect(url_for(target, waitlist=code, _anchor="early-access"), 303)

    if not same_origin():
        abort(403, description="Send this form from the North Signal site.")
    if request.form.get("website"):
        return answer("joined")  # filled the hidden field: a bot, so save nothing
    email = request.form.get("email", "").strip().lower()
    plan = request.form.get("plan", "unsure")
    if source not in SOURCES or plan not in PLANS or not valid_email(email):
        return answer("invalid")
    if not allow("waitlist"):
        return answer("busy")
    result = store("waitlist", {"email": email, "plan": plan, "source": source})
    # A repeat sign-up gets the same answer, so the form never reveals who is on the list.
    return answer("joined" if result in ("saved", "duplicate") else result)


@pages.route("/feedback", methods=["GET", "POST"])
def feedback():
    topic = request.values.get("page", "")
    form = {"page": topic if topic in TOPIC_KEYS else "other", "rating": "", "message": "", "email": ""}

    def show(status=200, error=None):
        return render_template(
            "feedback.html", form=form, topics=TOPICS, ratings=RATINGS, error=error,
            sent=request.method == "GET" and request.args.get("sent") == "1",
        ), status

    if request.method == "GET":
        return show()
    if not same_origin():
        abort(403, description="Send this form from the North Signal site.")
    if request.form.get("website"):
        return redirect(url_for(".feedback", sent=1), 303)
    form.update(
        rating=request.form.get("rating", "").strip(),
        message=request.form.get("message", "").replace("\r\n", "\n").strip(),
        email=request.form.get("email", "").strip().lower(),
    )
    if form["rating"] and form["rating"] not in RATINGS:
        return show(400, "Choose a rating from 1 to 5, or leave it blank.")
    if not form["message"]:
        return show(400, "Write a few words about what happened.")
    if len(form["message"]) > MESSAGE_LIMIT:
        return show(400, f"Keep feedback under {MESSAGE_LIMIT:,} characters.")
    if form["email"] and not valid_email(form["email"]):
        return show(400, "Check the email address, or leave it blank.")
    if not allow("feedback"):
        return show(429, "You’ve sent several messages in a short time. Try again in a few minutes.")
    result = store("feedback", {
        "rating": int(form["rating"]) if form["rating"] else None,
        "message": form["message"],
        "email": form["email"] or None,
        "page": form["page"],
    })
    if result == "saved":
        return redirect(url_for(".feedback", sent=1, page=form["page"]), 303)
    if result == "busy":
        return show(429, "Lots of feedback is arriving right now. Try again in a minute.")
    return show(503, "Feedback can’t be saved right now. Your message is still below, so you can try again later.")


@pages.app_context_processor
def intake_context():
    return {"waitlist_messages": WAITLIST_MESSAGES}
