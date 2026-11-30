"""Read-only view of the owner's real Coinbase balances.

Kept apart from the paper engine on purpose: this module imports nothing from the
paper code, the paper code imports nothing from here, and they share no keys or
settings. It only lists balances. It refuses to run with a key that can trade or
transfer, and it has no order, transfer or convert call anywhere.

Off unless all three are set on the server:
  COINBASE_LIVE_API_KEY_NAME     CDP key name (ECDSA, View permission only)
  COINBASE_LIVE_API_PRIVATE_KEY  the matching EC private key
  NORTH_LIVE_VIEW_PASSWORD       password for this page (HTTP Basic, any username)
"""
import hmac
from decimal import Decimal, InvalidOperation
from os import getenv

from flask import Blueprint, abort, current_app, render_template, request

live = Blueprint("live", __name__)

KEY_NAME = "COINBASE_LIVE_API_KEY_NAME"
PRIVATE_KEY = "COINBASE_LIVE_API_PRIVATE_KEY"
VIEW_PASSWORD = "NORTH_LIVE_VIEW_PASSWORD"
MIN_PASSWORD = 16
MAX_PAGES = 20  # 250 accounts per page is far more than anyone holds


def configured():
    return all(getenv(name, "").strip() for name in (KEY_NAME, PRIVATE_KEY, VIEW_PASSWORD))


def private_key():
    value = getenv(PRIVATE_KEY, "").strip()
    # Some dashboards store a pasted multi-line key with literal \n sequences.
    return value.replace("\\n", "\n") if "\n" not in value else value


def make_client():
    from coinbase.rest import RESTClient

    return RESTClient(api_key=getenv(KEY_NAME, "").strip(), api_secret=private_key(), timeout=10)


def password_ok():
    expected = getenv(VIEW_PASSWORD, "")
    auth = request.authorization
    given = auth.password if auth and auth.type == "basic" and auth.password else ""
    return len(expected) >= MIN_PASSWORD and hmac.compare_digest(
        given.encode(), expected.encode()
    )


def as_dict(response):
    return response.to_dict() if hasattr(response, "to_dict") else dict(response)


def amount(value):
    try:
        return Decimal(str((value or {}).get("value", "0")))
    except InvalidOperation:
        return Decimal(0)


def plain(value):
    return format(value.normalize(), "f")


def read_balances(client):
    """Every account with a non-zero balance, sorted by currency."""
    rows, cursor = [], None
    for _ in range(MAX_PAGES):
        page = as_dict(client.get_accounts(limit=250, cursor=cursor))
        for account in page.get("accounts") or []:
            available = amount(account.get("available_balance"))
            hold = amount(account.get("hold"))
            if available or hold:
                rows.append({
                    "currency": account.get("currency", "?"),
                    "name": account.get("name", ""),
                    "available": plain(available),
                    "hold": plain(hold),
                })
        if not page.get("has_next"):
            break
        cursor = page.get("cursor")
    rows.sort(key=lambda row: row["currency"])
    return rows


def no_store(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


@live.get("/live-balances")
def balances():
    if not configured():
        abort(404)  # switched off: look exactly like a missing page
    if not password_ok():
        return no_store(current_app.response_class(
            "Password required.", 401, {"WWW-Authenticate": 'Basic realm="North Signal live"'}
        ))
    status, rows, message = 200, [], None
    try:
        client = make_client()
        perms = as_dict(client.get_api_key_permissions())
        if perms.get("can_trade") or perms.get("can_transfer"):
            status = 403
            message = ("This key can trade or transfer. This page only runs with a View-only key: "
                       "create a new View-only key in the CDP portal and replace it on Render.")
        else:
            rows = read_balances(client)
    except Exception as exc:  # never echo provider responses: they can include key details
        current_app.logger.warning("Live balance read failed: %s", type(exc).__name__)
        status = 502
        message = ("Coinbase did not accept the request. Check that the key is ECDSA, "
                   "View-only, and that both values were pasted in full.")
    return no_store(current_app.make_response(
        (render_template("live.html", rows=rows, message=message), status)
    ))
