"""Stripe test-mode subscriptions. No live credential or price is accepted."""

import time
from urllib.parse import urlsplit

import sqlalchemy as sa
import stripe
from flask import (
    Blueprint,
    abort,
    current_app,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from .auth import require_csrf
from .db import accounts, engine, events

pages = Blueprint("billing", __name__)


def ready():
    cfg = current_app.config
    origin = urlsplit(cfg["PUBLIC_ORIGIN"])
    valid_origin = origin.scheme == "https" or (
        origin.scheme == "http" and origin.hostname in {"127.0.0.1", "localhost"}
    )
    return bool(
        cfg["SECRET_KEY"]
        and cfg["BILLING_TEST_ENABLED"]
        and valid_origin
        and origin.hostname
        and origin.path in {"", "/"}
        and not (origin.query or origin.fragment or origin.username)
        and cfg["STRIPE_KEY"].startswith("sk_test_")
        and cfg["STRIPE_SIGNING_SECRET"].startswith("whsec_")
        and cfg["STRIPE_PRICE"].startswith("price_")
    )


def service():
    return stripe.StripeClient(
        current_app.config["STRIPE_KEY"],
        http_client=stripe.RequestsClient(timeout=5),
        max_network_retries=0,
    ).v1


def lock_account(conn, criterion):
    # The write locks the row in Postgres and acquires SQLite's write lock.
    stmt = accounts.update().where(criterion).values(premium_until=accounts.c.premium_until)
    return conn.execute(stmt.returning(accounts)).mappings().first()


def finish(conn, account, **values):
    conn.execute(accounts.update().where(accounts.c.id == account["id"]).values(**values))


def reconcile(conn, account, api):
    """Read the provider's current state, regardless of event delivery order."""
    until, existing = 0, False
    prices = {current_app.config["STRIPE_PRICE"], *current_app.config["STRIPE_PREVIOUS_PRICES"]}
    subs = api.subscriptions.list(
        {"customer": account["stripe_customer"], "status": "all", "limit": 100}
    )
    for sub in subs.auto_paging_iter():
        if sub["livemode"] or sub["customer"] != account["stripe_customer"]:
            continue
        for item in sub["items"]["data"]:
            if item["price"]["id"] not in prices:
                continue
            if sub["status"] not in {"canceled", "incomplete_expired"}:
                existing = True
            if sub["status"] in {"active", "trialing"}:
                until = max(
                    until, int(item.get("current_period_end") or sub.get("current_period_end") or 0)
                )
    finish(conn, account, premium_until=until)
    return existing


def billing_form():
    if not ready():
        abort(503, description="Sandbox billing is offline.")
    if not g.account:
        abort(401)
    require_csrf()


@pages.post("/billing/checkout")
def checkout():
    billing_form()
    if not g.account["verified_at"]:
        return render_template(
            "account.html", message="Verify your email before starting test checkout."
        ), 403
    cfg = current_app.config
    api = service()
    origin = cfg["PUBLIC_ORIGIN"].rstrip("/")
    try:
        price = api.prices.retrieve(cfg["STRIPE_PRICE"])
        recurring = price.get("recurring") or {}
        if (
            price["livemode"]
            or not price["active"]
            or price["currency"] != "usd"
            or price["unit_amount"] != cfg["PREMIUM_MONTHLY_CENTS"]
            or recurring.get("interval") != "month"
            or recurring.get("interval_count") != 1
            or recurring.get("usage_type") != "licensed"
        ):
            abort(503, description="The sandbox price does not match the displayed plan.")
        with engine().begin() as conn:
            account = lock_account(conn, accounts.c.id == g.account["id"])
            customer = account["stripe_customer"]
            if not customer:
                obj = api.customers.create(
                    {"metadata": {"north_account": account["id"]}},
                    options={"idempotency_key": "north-customer-" + account["id"]},
                )
                customer = obj["id"]
                finish(conn, account, stripe_customer=customer)
            elif reconcile(conn, account, api):
                return redirect(url_for("account.overview"), 303)
            previous = account["checkout_session"]
            if previous:
                saved = api.checkout.sessions.retrieve(previous, {"expand": ["line_items"]})
                if saved["status"] == "open":
                    items = saved["line_items"]["data"]
                    if len(items) == 1 and items[0]["price"]["id"] == price["id"]:
                        return redirect(saved["url"], 303)
                    api.checkout.sessions.expire(previous)
            # A retry after a network/DB failure recovers the same provider session.
            key = f"north-checkout-{account['id']}-{previous or 'first'}-{price['id']}"
            result = api.checkout.sessions.create(
                {
                    "mode": "subscription",
                    "customer": customer,
                    "client_reference_id": account["id"],
                    "line_items": [{"price": price["id"], "quantity": 1}],
                    "success_url": origin + "/account",
                    "cancel_url": origin + "/pricing",
                },
                options={"idempotency_key": key},
            )
            finish(conn, account, checkout_session=result["id"])
        return redirect(result["url"], 303)
    except stripe.StripeError:
        abort(503, description="Stripe test mode is unavailable. Try again shortly.")


@pages.post("/billing/portal")
def portal():
    billing_form()
    if not g.account["stripe_customer"]:
        return redirect(url_for("account.overview"), 303)
    try:
        result = service().billing_portal.sessions.create(
            {
                "customer": g.account["stripe_customer"],
                "return_url": current_app.config["PUBLIC_ORIGIN"].rstrip("/") + "/account",
            }
        )
        return redirect(result["url"], 303)
    except stripe.StripeError:
        abort(503, description="The sandbox customer portal is unavailable.")


@pages.post("/billing/webhook")
def webhook():
    if not ready():
        abort(503)
    try:
        event = stripe.Webhook.construct_event(
            request.get_data(),
            request.headers.get("Stripe-Signature", ""),
            current_app.config["STRIPE_SIGNING_SECRET"],
            tolerance=300,
        )
    except (ValueError, stripe.SignatureVerificationError):
        abort(400)
    if event["livemode"] is not False:
        abort(400)
    if event["type"] not in {
        "customer.subscription.created",
        "customer.subscription.updated",
        "customer.subscription.deleted",
        "checkout.session.completed",
    }:
        return "", 204
    customer = event["data"]["object"].get("customer")
    if not isinstance(customer, str) or not customer:
        abort(400)
    try:
        with engine().begin() as conn:
            account = lock_account(conn, accounts.c.stripe_customer == customer)
            if not account or conn.scalar(sa.select(events.c.id).where(events.c.id == event["id"])):
                return "", 204
            reconcile(conn, account, service())
            conn.execute(events.insert().values(id=event["id"], processed_at=int(time.time())))
    except stripe.StripeError:
        abort(503)
    return "", 204
