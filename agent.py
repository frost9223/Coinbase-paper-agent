"""Coinbase Advanced Trade spot agent for Python 3.11+."""
import argparse
import json
import os
import sqlite3
import sys
import time
import uuid
from decimal import ROUND_DOWN, ROUND_UP, Decimal, InvalidOperation
from math import gcd
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "https://api.coinbase.com/api/v3/brokerage"
PRODUCTS = ("BTC-USD", "ETH-USD")
MINUTE = 60
DEFAULT_FAST = 5
DEFAULT_SLOW = 20
MAX_FAST = 20
MAX_SLOW = 50
UNRESOLVED = "status IN ('submitting', 'unknown') OR (status='accepted' AND order_id IS NULL)"


def positive(raw):
    try:
        value = Decimal(str(raw))
    except InvalidOperation as error:
        raise ValueError("Expected a decimal number") from error
    if not value.is_finite() or value <= 0:
        raise ValueError("Expected a finite positive number")
    return value


def public(path, **params):
    query = "?" + urlencode(params) if params else ""
    request = Request(API + "/market/products" + path + query,
                      headers={"Cache-Control": "no-cache", "Accept": "application/json"})
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def _parse_period(raw, default, minimum, maximum, name):
    if raw is None:
        return default
    message = f"Enter a whole number from {minimum} to {maximum} for the {name} SMA period."
    try:
        period = Decimal(raw)
    except InvalidOperation as error:
        raise ValueError(message) from error
    if period.is_finite() and minimum <= period <= maximum and period == period.to_integral_value():
        return int(period)
    raise ValueError(message)


def parse_strategy_periods(fast_raw, slow_raw):
    """Validate optional SMA periods, using each default when its value is absent."""
    fast = _parse_period(fast_raw, DEFAULT_FAST, 2, MAX_FAST, "fast")
    slow = _parse_period(slow_raw, DEFAULT_SLOW, 3, MAX_SLOW, "slow")
    if fast >= slow:
        raise ValueError("The slow SMA period must be longer than the fast SMA period.")
    return fast, slow


def signal(product, fast=DEFAULT_FAST, slow=DEFAULT_SLOW):
    end = int(time.time()) // MINUTE * MINUTE
    response = public(f"/{product}/candles", start=end - (slow + 3) * MINUTE, end=end,
                      granularity="ONE_MINUTE", limit=slow + 4)
    closes = {int(row["start"]): positive(row["close"]) for row in response["candles"]}
    starts = range(end - (slow + 1) * MINUTE, end, MINUTE)
    if any(start not in closes for start in starts):
        raise ValueError(f"Coinbase has not published all {slow + 1} completed candles yet")
    prices = [closes[start] for start in starts]
    return end, prices[-1], crossover(prices, fast, slow)


def crossover(prices, fast=DEFAULT_FAST, slow=DEFAULT_SLOW):
    """Evaluate an SMA crossover from the latest slow + 1 chronological closes."""
    divisor = gcd(fast, slow)
    fast_weight, slow_weight = slow // divisor, fast // divisor
    previous = sum(prices[-fast - 1:-1]) * fast_weight - sum(prices[-slow - 1:-1]) * slow_weight
    current = sum(prices[-fast:]) * fast_weight - sum(prices[-slow:]) * slow_weight
    if previous <= 0 < current:
        return "BUY"
    if previous >= 0 > current:
        return "SELL"
    return "HOLD"


def round_to(value, increment, rounding):
    return (value / increment).to_integral_value(rounding=rounding) * increment


def order_payload(product, side, reference, budget, details):
    if details.get("product_type") != "SPOT" or any(
        details.get(flag) for flag in ("trading_disabled", "is_disabled", "cancel_only",
                                       "post_only", "auction_mode")
    ):
        raise ValueError("Product is unavailable for this spot order")
    tick = positive(details["price_increment"])
    if side == "BUY":
        limit = round_to(reference * Decimal("1.0025"), tick, ROUND_DOWN)
    else:
        limit = round_to(reference * Decimal("0.9975"), tick, ROUND_UP)
    if side == "BUY":
        budget *= Decimal("0.98")  # Leave room for estimated commissions.
    size = round_to(budget / max(limit, reference), positive(details["base_increment"]),
                    ROUND_DOWN)
    if (size < positive(details["base_min_size"]) or
            size * limit < positive(details["quote_min_size"])):
        raise ValueError("Order is below Coinbase's minimum size")
    return {"product_id": product, "side": side, "order_configuration": {
        "sor_limit_ioc": {"base_size": format(size, "f"), "limit_price": format(limit, "f")}
    }}


def live_client():
    from coinbase.rest import RESTClient

    if os.environ.get("COINBASE_ENABLE_LIVE") != "yes":
        raise ValueError("Set COINBASE_ENABLE_LIVE=yes to use live mode")
    return RESTClient(api_key=None, api_secret=None, timeout=10,
                      key_file=os.environ["COINBASE_KEY_FILE"])


def live_order(client, db, product, candle_end, side, reference, budget):
    if db.execute("SELECT 1 FROM orders WHERE product=? AND candle_end=?",
                  (product, candle_end)).fetchone():
        print("This signal already has a recorded submission attempt.", flush=True)
        return
    payload = order_payload(product, side, reference, budget, public(f"/{product}"))
    path = "/api/v3/brokerage/orders"
    preview = client.post(path + "/preview", data=payload)
    print(json.dumps({"order": payload, "coinbase_preview": preview}, indent=2), flush=True)
    preview_id = preview.get("preview_id")
    if not preview_id or preview.get("errs"):
        raise ValueError("Coinbase did not return an error-free preview")
    if side == "BUY":
        order = payload["order_configuration"]["sor_limit_ioc"]
        gross = positive(order["base_size"]) * positive(order["limit_price"])
        commission = Decimal(str(preview["commission_total"]))
        if (not commission.is_finite() or commission < 0 or gross + commission > budget or
                positive(preview["order_total"]) > budget):
            raise ValueError("Coinbase's estimated buy cost exceeds the requested USD budget")
    if os.path.exists("STOP"):
        return
    client_id = str(uuid.uuid4())
    approval = f"SUBMIT {client_id}"
    if input(f"Type {approval} to place this live order: ").strip() != approval:
        print("Order declined.", flush=True)
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        if time.time() >= candle_end + MINUTE or os.path.exists("STOP"):
            raise ValueError("Signal expired or stop file is present")
        if db.execute(f"SELECT 1 FROM orders WHERE {UNRESOLVED}").fetchone():
            raise ValueError("Another order needs reconciliation")
        db.execute("INSERT INTO orders VALUES (?, ?, ?, 'submitting', NULL)",
                   (product, candle_end, client_id))
    print(f"Submitting Coinbase client order ID {client_id}", flush=True)
    result = client.post(path, data={**payload, "client_order_id": client_id,
                                     "preview_id": preview_id})
    print(json.dumps(result, indent=2), flush=True)
    status = ("accepted" if result.get("success") is True else
              "rejected" if result.get("success") is False else "unknown")
    order_id = (result.get("success_response") or {}).get("order_id")
    with db:
        db.execute("UPDATE orders SET status=?, order_id=? WHERE client_id=?",
                   (status, order_id, client_id))
    if status == "unknown" or (status == "accepted" and not order_id):
        raise ValueError("Coinbase did not return a complete acknowledgement")
    if order_id and status == "accepted":
        print(json.dumps(client.get_order(order_id).to_dict(), indent=2), flush=True)


def paper_order(db, product, end, side, price, budget):
    fee = Decimal("0.006")
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT candle_end, cash, units FROM paper WHERE product=?",
                         (product,)).fetchone()
        if row and row[0] >= end:
            return
        cash, units = map(Decimal, row[1:] if row else ("1000", "0"))
        if side == "BUY" and cash >= budget and units == 0:
            cash -= budget
            units = budget / (price * (1 + fee))
        elif side == "SELL" and units > 0:
            cash += units * price * (1 - fee)
            units = Decimal(0)
        db.execute("INSERT OR REPLACE INTO paper VALUES (?, ?, ?, ?)",
                   (product, end, str(cash), str(units)))
    print(f"Paper cash USD {cash:.2f} | base {units:.8f} | equity USD {cash + units * price:.2f}",
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--product", choices=PRODUCTS, default="BTC-USD")
    parser.add_argument("--usd", help="USD budget per buy or reference size per live sell")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--reconcile", metavar="COINBASE_ORDER_ID",
                        help="Verify a Coinbase order and resolve its pending journal entry")
    args = parser.parse_args()
    if args.live and (args.usd is None or not sys.stdin.isatty()):
        parser.error("--live requires an explicit --usd amount and an interactive terminal")
    budget = positive(args.usd if args.usd is not None else "10")
    if budget > (100 if args.live else 1000):
        parser.error("Maximum size is $100 live or $1,000 paper")
    client = live_client() if args.live or args.reconcile else None
    with sqlite3.connect("trading.sqlite3") as db:
        db.execute("""CREATE TABLE IF NOT EXISTS orders (
            product TEXT, candle_end INTEGER, client_id TEXT, status TEXT, order_id TEXT,
            PRIMARY KEY (product, candle_end))""")
        db.execute("""CREATE TABLE IF NOT EXISTS paper (
            product TEXT PRIMARY KEY, candle_end INTEGER, cash TEXT, units TEXT)""")
        if args.reconcile:
            order = client.get_order(args.reconcile).to_dict()["order"]
            with db:
                cursor = db.execute(
                    f"UPDATE orders SET status='accepted', order_id=? WHERE ({UNRESOLVED})"
                    " AND client_id=? AND product=?",
                    (order["order_id"], order["client_order_id"], order["product_id"]),
                )
                if cursor.rowcount != 1:
                    raise ValueError("No matching unresolved submission in this journal")
            print(json.dumps(order, indent=2))
            return
        seen = None
        while not os.path.exists("STOP"):
            if client and db.execute(f"SELECT 1 FROM orders WHERE {UNRESOLVED}").fetchone():
                raise ValueError("An earlier order needs reconciliation in Coinbase before resuming")
            try:
                end, price, side = signal(args.product)
            except (ValueError, OSError, KeyError) as error:
                if args.once:
                    raise
                print(f"Market data unavailable ({type(error).__name__}). Retrying.", flush=True)
            else:
                if end != seen:
                    print(f"{args.product} | close {price} USD | {side}", flush=True)
                    if client and side != "HOLD":
                        live_order(client, db, args.product, end, side, price, budget)
                    elif not client:
                        paper_order(db, args.product, end, side, price, budget)
                    seen = end
            if args.once:
                return
            time.sleep(10)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
    except Exception as error:
        print(f"Agent stopped ({type(error).__name__}).", file=sys.stderr)
        if isinstance(error, ValueError):
            print(str(error), file=sys.stderr)
        sys.exit(1)
