"""One server-side access level for every endpoint, checked before the view runs.

An endpoint missing from RULES is refused, so a new page is closed until someone
gives it a level. Views keep their own checks too; this is the outer gate.
Data-dependent limits inside a page (Coinbase data on /analytics) stay in the view.
"""
from flask import abort, current_app, g, jsonify, redirect, render_template, request, url_for

from .auth import is_premium

ANYONE = "anyone"
MARKET_DATA = "market_data"  # sample-only and invitation checks run before the view
SIGNED_IN = "signed_in"
VERIFIED = "verified"
PREMIUM = "premium"
WEBHOOK = "webhook"  # authenticated by the provider's signature in the view, never by session
LIVE_OWNER = "live_owner"  # live pages: the view checks its own password, never the session

LEVELS = (ANYONE, MARKET_DATA, SIGNED_IN, VERIFIED, PREMIUM, WEBHOOK, LIVE_OWNER)

RULES = {
    # Public pages, simulator and price feeds
    "research.home": ANYONE,
    "research.pricing": ANYONE,
    "research.terms": ANYONE,
    "research.privacy": ANYONE,
    "intake.waitlist": ANYONE,  # same-origin form; saves to Supabase, never the session
    "intake.feedback": ANYONE,  # same
    "robots_txt": ANYONE,
    "research.metrics": ANYONE,  # Coinbase data inside needs Premium (checked in the view)
    "research.lab": ANYONE,  # same
    "dashboard": ANYONE,
    "backtest.index": MARKET_DATA,
    "market_signal": MARKET_DATA,
    "paper_quote": MARKET_DATA,
    "market.market_snapshot": MARKET_DATA,
    "health": ANYONE,
    "favicon": ANYONE,
    "apple_touch_icon": ANYONE,
    "static": ANYONE,
    # Account entry points
    "account.register": ANYONE,
    "account.login": ANYONE,
    "account.logout": ANYONE,  # harmless when signed out; a stale tab must still sign out
    "account.forgot": ANYONE,
    "account.reset": ANYONE,
    "account.identity_sign_in": ANYONE,  # needs a verified provider token for a linked account
    "account.identity_sign_up": ANYONE,  # needs a verified provider token; never takes over a verified account
    # Signed in
    "account.overview": SIGNED_IN,
    "account.resend": SIGNED_IN,
    "account.verify": SIGNED_IN,
    "account.identity_link": SIGNED_IN,
    "account.identity_refresh": SIGNED_IN,  # also needs a live bridge session and a fresh provider token
    "account.identity_unlink": SIGNED_IN,  # password session only, with a fresh password
    "billing.portal": SIGNED_IN,
    # Verified email
    "account.accept_beta": VERIFIED,
    "billing.checkout": VERIFIED,
    # Premium
    "research.explain": PREMIUM,
    # Provider callbacks
    "billing.webhook": WEBHOOK,
    # Owner only, off unless configured (northsignal/live.py, northsignal/live_trade.py)
    "live.balances": LIVE_OWNER,
    "live_trade.trade_page": LIVE_OWNER,
    "live_trade.preview": LIVE_OWNER,  # also checks the request's origin
    "live_trade.confirm": LIVE_OWNER,  # also needs a single-use preview token
}

# Endpoints that never read the session cookie.
SESSIONLESS = {
    "billing.webhook", "live.balances", "live_trade.trade_page", "live_trade.preview",
    "live_trade.confirm", "static", "health", "favicon", "apple_touch_icon", "robots_txt",
    "intake.waitlist", "intake.feedback",
}


def offline_answer(endpoint):
    """A switched-off feature answers the same way whether or not anyone is signed in."""
    from . import billing, identity  # late import: both modules import auth, as this one does

    if endpoint == "account.accept_beta" and not current_app.config["BETA_INVITE_ONLY"]:
        return 404, None
    if endpoint == "billing.checkout":
        if current_app.config["SAMPLE_ONLY"]:
            return 503, "Checkout is closed during the sample preview."
        if current_app.config["BETA_INVITE_ONLY"]:
            return 503, "Checkout is closed during the free private beta."
    if endpoint in ("billing.checkout", "billing.portal") and not billing.ready():
        return 503, "Sandbox billing is offline."
    if endpoint in (
        "account.identity_link", "account.identity_refresh", "account.identity_unlink"
    ) and not identity.configured():
        return 404, None
    return None


def level_for(endpoint, rules=None):
    return (RULES if rules is None else rules).get(endpoint)


def to_sign_in(endpoint):
    # Keep each endpoint's existing signed-out answer: API-style posts refuse, pages redirect.
    if endpoint in ("billing.checkout", "billing.portal"):
        abort(401)
    if endpoint == "account.identity_link":
        abort(403, description="Sign in again or try later.")
    return redirect(url_for("account.login"), 302 if request.method in ("GET", "HEAD") else 303)


def install(app, rules=None):
    table = RULES if rules is None else rules
    unknown = {level for level in table.values() if level not in LEVELS}
    if unknown:
        raise ValueError(f"Unknown access levels: {sorted(unknown)}")

    @app.before_request
    def enforce_access():
        endpoint = request.endpoint
        if endpoint is None:
            return None  # no route matched: let Flask answer 404 or 405
        level = table.get(endpoint)
        if level is None:
            abort(403)  # closed by default: no access level declared
        if level == MARKET_DATA:
            return market_refusal(as_json=endpoint != "backtest.index")
        if level in (ANYONE, WEBHOOK, LIVE_OWNER):
            return None
        offline = offline_answer(endpoint)
        if offline:
            abort(offline[0], description=offline[1])
        account = g.get("account")
        if level == PREMIUM and not is_premium():
            return premium_notice()
        if not account:
            return to_sign_in(endpoint)
        if level == VERIFIED and not account["verified_at"]:
            if endpoint == "account.accept_beta":
                return render_template(
                    "account.html", message="Verify your email before accepting an invitation."
                ), 403
            return render_template(
                "account.html", message="Verify your email before starting test checkout."
            ), 403
        return None


def market_open():
    """One policy for the paper page, direct feeds, backtests and historical research."""
    cfg = current_app.config
    return not cfg["SAMPLE_ONLY"] and (
        not cfg["BETA_INVITE_ONLY"] or g.get("beta_accepted", False)
    )


def market_refusal(*, as_json=False):
    if market_open():
        return None
    status = 403
    if current_app.config["SAMPLE_ONLY"]:
        title = "Market data is paused"
        message = "Explore synthetic data in Analytics and Strategy Lab while historical reports and backtests are paused."
    elif g.get("beta_unavailable"):
        status = 503
        title = "Beta access unavailable"
        message = "We couldn’t check your invitation. Try again shortly."
    else:
        title = "Invitation required"
        message = "Sign in to North Signal with the invited email and accept your invitation in Account."
    if as_json:
        return jsonify(error=title + "."), status, {"Cache-Control": "no-store"}
    return render_template("notice.html", title=title, message=message), status


def premium_notice():
    # Same answer the research views give, signed in or not.
    return render_template(
        "notice.html",
        title="Premium research",
        message="Open pricing to review Premium access, or explore the sample workspace.",
    ), 403
