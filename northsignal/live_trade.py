"""Live spot orders on the owner's Coinbase account, each previewed and confirmed.

Kept apart from the paper engine and from the read-only balance page:
- its own key (Trade permission, never Transfer), password, switch and limits;
- it imports no paper code, and no paper code reads anything here;
- market orders only, placed only after a Coinbase preview that the owner
  confirms with a single-use token that expires after two minutes;
- the owner's limits, set on the server and never chosen here: which products,
  the most per order and the most per day, in dollars, counting this page's own
  orders since midnight Chicago time.

Off (a plain 404) unless NORTH_LIVE_TRADING is "on" and the key and password are set:
  COINBASE_LIVE_TRADE_API_KEY_NAME     CDP key name (ECDSA, Trade permission, not Transfer)
  COINBASE_LIVE_TRADE_API_PRIVATE_KEY  the matching EC private key
  NORTH_LIVE_TRADE_PASSWORD            password for these pages (HTTP Basic, any username)
  NORTH_LIVE_TRADE_PRODUCTS            comma-separated products, such as XXX-USD
  NORTH_LIVE_TRADE_MAX_ORDER_USD       most per order, in dollars
  NORTH_LIVE_TRADE_MAX_DAY_USD         most per day, in dollars

Previews and not-yet-listed orders live in this process's memory, so trading needs one
web process (gunicorn's default). When the server reports several (Render sets
WEB_CONCURRENCY from the plan's CPUs), every page refuses to trade. Orders are placed one
at a time, so a threaded server can't let two confirms pass the daily limit together.
"""
import hmac
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from os import getenv
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, render_template, request
from werkzeug.exceptions import HTTPException

from .live import as_dict, no_store, plain, read_balances

live_trade = Blueprint("live_trade", __name__)

SWITCH = "NORTH_LIVE_TRADING"
KEY_NAME = "COINBASE_LIVE_TRADE_API_KEY_NAME"
PRIVATE_KEY = "COINBASE_LIVE_TRADE_API_PRIVATE_KEY"
PASSWORD = "NORTH_LIVE_TRADE_PASSWORD"
PRODUCTS = "NORTH_LIVE_TRADE_PRODUCTS"
MAX_ORDER = "NORTH_LIVE_TRADE_MAX_ORDER_USD"
MAX_DAY = "NORTH_LIVE_TRADE_MAX_DAY_USD"

MIN_PASSWORD = 16
PREFIX = "ns-live-"  # marks this page's orders in Coinbase's order history
DAY_ZONE = ZoneInfo("America/Chicago")
PREVIEW_SECONDS = 120
LARGEST = Decimal("1e12")  # past this a number is a typo, not a limit
MAX_PENDING = 20
MAX_PAGES = 20
DONE = {"FILLED", "CANCELLED", "EXPIRED", "FAILED"}
PRODUCT_ID = re.compile(r"^[A-Z0-9]{1,15}-(USD|USDC)$")
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)

_pending = {}
_unseen = set()  # orders placed here that Coinbase's order list has not shown yet
_lock = threading.Lock()
_placing = threading.Lock()  # held from the limit check until the order is counted


def configured():
    return getenv(SWITCH, "").strip().lower() == "on" and all(
        getenv(name, "").strip() for name in (KEY_NAME, PRIVATE_KEY, PASSWORD)
    )


def private_key():
    value = getenv(PRIVATE_KEY, "").strip()
    return value.replace("\\n", "\n") if "\n" not in value else value


def make_client():
    from coinbase.rest import RESTClient

    return RESTClient(api_key=getenv(KEY_NAME, "").strip(), api_secret=private_key(), timeout=10)


def password_ok():
    expected = getenv(PASSWORD, "")
    auth = request.authorization
    given = auth.password if auth and auth.type == "basic" and auth.password else ""
    return len(expected) >= MIN_PASSWORD and hmac.compare_digest(
        given.encode(), expected.encode()
    )


def same_origin():
    """POSTs must come from these pages: Basic auth alone would let another site post."""
    source = request.headers.get("Origin") or request.headers.get("Referer") or ""
    return urlsplit(source).netloc == request.host


def money(text):
    """A positive dollar amount under a trillion, or None. Accepts 5, 5.00, $5 and 1,000."""
    try:
        value = Decimal(str(text).strip().replace("$", "").replace(",", ""))
    except InvalidOperation:
        return None
    return value if value.is_finite() and 0 < value < LARGEST else None


def dec(value):
    try:
        number = Decimal(str(value if value not in (None, "") else "0"))
    except InvalidOperation:
        return Decimal(0)
    return number if number.is_finite() else Decimal(0)


def floor(value, step):
    step = dec(step)
    if step <= 0:
        return value
    return (value / step).to_integral_value(ROUND_DOWN) * step


def settings():
    """The owner's limits, and the names of any settings that are missing or wrong."""
    problems, products = [], []
    for item in getenv(PRODUCTS, "").split(","):
        item = item.strip().upper()
        if item and item not in products:
            products.append(item)
    if not products or not all(PRODUCT_ID.match(item) for item in products):
        problems.append(PRODUCTS)
    max_order, max_day = money(getenv(MAX_ORDER, "")), money(getenv(MAX_DAY, ""))
    if max_order is None:
        problems.append(MAX_ORDER)
    if max_day is None:
        problems.append(MAX_DAY)
    return {"products": products, "max_order": max_order, "max_day": max_day}, problems


def day_start(now=None):
    """Midnight Chicago time today, in UTC."""
    local = (now or datetime.now(timezone.utc)).astimezone(DAY_ZONE)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)


def todays_orders(client, now=None):
    """This page's orders since midnight Chicago time. Fails closed if the list runs long."""
    start = day_start(now).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows, cursor = [], None
    for _ in range(MAX_PAGES):
        page_ = as_dict(client.list_orders(start_date=start, limit=100, cursor=cursor))
        rows.extend(
            order for order in page_.get("orders") or []
            if str(order.get("client_order_id") or "").startswith(PREFIX)
        )
        if not page_.get("has_next"):
            return rows
        cursor = page_.get("cursor")
    raise RuntimeError("Too many orders today to total safely")


def still_unseen(orders):
    """Order IDs placed here that are missing from the list the daily limit counts."""
    with _lock:
        _unseen.difference_update(o.get("order_id") for o in orders)
        return set(_unseen)


def tally(orders):
    """Dollars this page has moved today, and whether any order is still settling."""
    used = sum((dec(o.get("filled_value")) + dec(o.get("total_fees")) for o in orders), Decimal(0))
    busy = any(str(o.get("status") or "") not in DONE for o in orders)
    return used, busy


def currencies(products):
    return {part for product in products for part in product.split("-")}


def remember(order):
    now = time.monotonic()
    with _lock:
        for token in [t for t, o in _pending.items() if o["expires"] <= now]:
            del _pending[token]
        while len(_pending) >= MAX_PENDING:
            _pending.pop(next(iter(_pending)))
        token = secrets.token_urlsafe(24)
        _pending[token] = {**order, "expires": now + PREVIEW_SECONDS}
    return token


def take(token):
    """A preview's order, once. Expired or unknown tokens give None."""
    with _lock:
        order = _pending.pop(token, None) if token else None
    return order if order and order["expires"] > time.monotonic() else None


def readable(items):
    """Coinbase sends errors and warnings as codes or small objects."""
    out = []
    for item in items or []:
        if isinstance(item, dict):
            item = item.get("message") or item.get("preview_failure_reason") or item.get("error") or ""
        text = str(item).removeprefix("PREVIEW_").replace("_", " ").strip().lower()
        if text:
            out.append(text)
    return out


def usd(value):
    """Dollars with cents; tiny amounts such as fees keep their extra digits."""
    value = dec(value)
    if value and value < 1 and value != value.quantize(Decimal("0.01")):
        return "$" + plain(value)
    return f"${value:,.2f}"


def local_time(text):
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return f"{moment.astimezone(DAY_ZONE):%I:%M %p}".lstrip("0")


def page(code=200, **context):
    response = current_app.make_response((render_template("live_trade.html", **context), code))
    response.headers["Content-Security-Policy"] = CSP
    return no_store(response)


def stop(status, message):
    abort(page(status, mode="message", message=message))


def gate(post=False):
    """Every check a live trade request needs before it reaches Coinbase."""
    if not configured():
        abort(404)  # switched off: look exactly like a missing page
    if not password_ok():
        abort(no_store(current_app.response_class(
            "Password required.", 401,
            {"WWW-Authenticate": 'Basic realm="North Signal live trading"'},
        )))
    if post and not same_origin():
        stop(403, "This form has to be sent from the live trading page itself. Nothing was ordered.")
    if request.environ.get("wsgi.multiprocess"):
        stop(503, "Live trading is off because this server runs more than one web process, so a "
             "preview could land in one and its confirm in another. Set WEB_CONCURRENCY to 1 on "
             "Render. Nothing was ordered.")
    limits, problems = settings()
    if problems:
        stop(503, "Live trading is off until these settings are fixed on Render: "
             + ", ".join(problems) + ". Nothing was ordered.")
    try:
        client = make_client()
        perms = as_dict(client.get_api_key_permissions())
    except Exception as exc:  # never echo provider responses: they can include key details
        current_app.logger.warning("Live trade key check failed: %s", type(exc).__name__)
        stop(502, "Coinbase did not accept the trade key. Check that it is ECDSA with Trade "
             "permission, that its IP allowlist has Render's outbound addresses, and that both "
             "values were pasted in full. Nothing was ordered.")
    if perms.get("can_transfer"):
        stop(403, "This key can transfer funds. Live trading only runs with a key that has "
             "Trade permission and not Transfer. Nothing was ordered.")
    if not perms.get("can_trade"):
        stop(403, "This key can't trade. Create a key with Trade permission (not Transfer) "
             "and replace it on Render. Nothing was ordered.")
    return client, limits


def coinbase_down(step, exc):
    current_app.logger.warning("Live trade %s failed: %s", step, type(exc).__name__)
    stop(502, "Coinbase didn't answer. Nothing was ordered. Try again in a moment.")


def within_limits(client, limits, product, amount):
    """Refuse anything outside the owner's limits, counting today's orders afresh."""
    if product not in limits["products"]:
        stop(400, f"{product or 'That coin'} is not on your list. Nothing was ordered.")
    if amount > limits["max_order"]:
        stop(400, f"That's over your limit of {usd(limits['max_order'])} per order. Nothing was ordered.")
    try:
        orders = todays_orders(client)
    except Exception as exc:
        coinbase_down("order history", exc)
    if still_unseen(orders):  # the daily limit must see every order this page placed
        stop(409, "Coinbase's order list doesn't show your last order yet, so the daily limit "
             "can't count it. Wait a moment and reload. If it still doesn't show, set "
             "NORTH_LIVE_TRADING to off on Render and tell Claude. Nothing was ordered.")
    used, busy = tally(orders)
    if busy:
        stop(409, "An earlier order is still settling. Wait a moment, reload, then try again. "
             "Nothing was ordered.")
    if used + amount > limits["max_day"]:
        left = max(limits["max_day"] - used, Decimal(0))
        stop(400, f"That's over your limit of {usd(limits['max_day'])} per day: {usd(left)} left "
             "today. Nothing was ordered.")


@live_trade.get("/live-trade")
def trade_page():
    client, limits = gate()
    try:
        orders = todays_orders(client)
        wanted = currencies(limits["products"])
        balances = [row for row in read_balances(client) if row["currency"] in wanted]
    except Exception as exc:
        coinbase_down("page load", exc)
    used, busy = tally(orders)
    unseen = bool(still_unseen(orders))
    rows = [{
        "time": local_time(o.get("created_time")),
        "product": o.get("product_id", ""),
        "side": str(o.get("side", "")).title(),
        "value": usd(dec(o.get("filled_value")) + dec(o.get("total_fees"))),
        "status": str(o.get("status", "")).title(),
    } for o in orders]
    return page(
        mode="form", limits=limits, usd=usd, used=usd(used),
        left=usd(max(limits["max_day"] - used, Decimal(0))), busy=busy, unseen=unseen,
        balances=balances, orders=rows,
    )


@live_trade.post("/live-trade/preview")
def preview():
    client, limits = gate(post=True)
    product = request.form.get("product", "").strip().upper()
    side = request.form.get("side", "").strip().upper()
    amount = money(request.form.get("amount", ""))
    if side not in ("BUY", "SELL") or amount is None:
        stop(400, "Choose Buy or Sell and an amount above zero. Nothing was ordered.")
    within_limits(client, limits, product, amount)
    try:
        info = as_dict(client.get_product(product))
        if any(info.get(flag) for flag in (
            "trading_disabled", "is_disabled", "cancel_only", "limit_only", "post_only", "view_only"
        )):
            stop(400, f"Coinbase isn't taking market orders for {product} right now. Nothing was ordered.")
        if side == "BUY":
            size = floor(amount, info.get("quote_increment"))
            smallest = dec(info.get("quote_min_size"))
            if size <= 0 or size < smallest:
                stop(400, f"Coinbase's smallest {product} buy is {usd(smallest)}. Nothing was ordered.")
            order = {"quote_size": plain(size)}
            result = as_dict(client.preview_market_order_buy(product_id=product, quote_size=order["quote_size"]))
        else:
            books = as_dict(client.get_best_bid_ask(product_ids=[product])).get("pricebooks") or []
            bids = (books[0].get("bids") if books else None) or []
            bid = dec(bids[0].get("price")) if bids else Decimal(0)
            if bid <= 0:
                stop(502, f"Coinbase didn't return a price for {product}. Nothing was ordered.")
            size = floor(amount / bid, info.get("base_increment"))
            smallest = dec(info.get("base_min_size"))
            if size <= 0 or size < smallest:
                stop(400, f"Coinbase's smallest {product} sell is {plain(smallest)} "
                     f"{product.split('-')[0]}, about {usd(smallest * bid)}. Nothing was ordered.")
            order = {"base_size": plain(size)}
            result = as_dict(client.preview_market_order_sell(product_id=product, base_size=order["base_size"]))
    except HTTPException:
        raise  # one of the stop() answers above
    except Exception as exc:
        coinbase_down("preview", exc)
    errors = readable(result.get("errs"))
    if errors:
        stop(400, "Coinbase turned down this order: " + "; ".join(errors) + ". Nothing was ordered.")
    token = remember({"product": product, "side": side, "amount": amount, **order})
    return page(
        mode="preview", token=token, product=product, side=side.title(), amount=usd(amount),
        size=result.get("base_size") or order.get("base_size") or "",
        base=product.split("-")[0], bid=result.get("best_bid", ""), ask=result.get("best_ask", ""),
        fee=usd(result.get("commission_total")), total=usd(result.get("order_total")),
        warnings=readable(result.get("warning")), minutes=PREVIEW_SECONDS // 60,
    )


@live_trade.post("/live-trade/confirm")
def confirm():
    client, limits = gate(post=True)
    order = take(request.form.get("token", ""))
    if not order:
        stop(410, "That preview was already used or has expired, so this tap did nothing. If you "
             "tapped Confirm twice, the first tap may have placed the order: check today's orders "
             "on the live trading page before trying again.")
    # One order at a time: a second confirm waits here, then counts the first one.
    with _placing:
        # The limits or today's total may have changed since the preview.
        within_limits(client, limits, order["product"], order["amount"])
        client_order_id = PREFIX + uuid.uuid4().hex
        try:
            if order["side"] == "BUY":
                placed = as_dict(client.market_order_buy(
                    client_order_id=client_order_id, product_id=order["product"],
                    quote_size=order["quote_size"],
                ))
            else:
                placed = as_dict(client.market_order_sell(
                    client_order_id=client_order_id, product_id=order["product"],
                    base_size=order["base_size"],
                ))
        except Exception as exc:
            current_app.logger.warning("Live trade order call failed: %s", type(exc).__name__)
            stop(502, "Coinbase didn't answer, so the order may or may not have been placed. Check "
                 "today's orders on the live trading page or in Coinbase before trying again.")
        if not placed.get("success"):
            error = placed.get("error_response") or {}
            reason = readable([
                error.get("message") or error.get("new_order_failure_reason")
                or error.get("preview_failure_reason") or error.get("error")
                or placed.get("failure_reason") or "no reason given"
            ])
            stop(400, "Coinbase did not place the order: " + "; ".join(reason) + ". Nothing was ordered.")
        order_id = (placed.get("success_response") or {}).get("order_id") or placed.get("order_id") or ""
        if order_id:
            with _lock:
                _unseen.add(order_id)
    details, counted = {}, False
    try:
        details = as_dict(client.get_order(order_id)).get("order") or {}
        counted = order_id not in still_unseen(todays_orders(client))
    except Exception as exc:
        current_app.logger.warning("Live trade order lookup failed: %s", type(exc).__name__)
    return page(
        mode="result", product=order["product"], side=order["side"].title(),
        amount=usd(order["amount"]), order_id=order_id,
        order_status=str(details.get("status") or "Placed").title(),
        filled=details.get("filled_size") or "", price=details.get("average_filled_price") or "",
        fees=usd(details.get("total_fees")) if details else "", counted=counted,
    )
